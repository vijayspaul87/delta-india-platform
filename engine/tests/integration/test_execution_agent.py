"""Execution agent against the fake exchange + real Postgres/Redis (PLAN.md §12 Phase 3)."""

import asyncio
import time
import uuid

import pytest

from engine.agents.execution.agent import ExecutionAgent
from engine.common.delta.client import DeltaClient
from engine.common.products import ProductCache
from engine.common.secrets import DeltaCredentials, KeyKind
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state, set_kill_state
from engine.common.trading.models import Action, OrderIntent, Status
from engine.common.trading.streams import ALERTS, APPROVED, CONTROL, OUTCOMES
from engine.tests.fakes.fake_delta import PRODUCTS, FakeDelta

TRADE = DeltaCredentials(KeyKind.TRADE, "test-key", "test-secret")


@pytest.fixture
async def exch():
    fake = FakeDelta()
    client = DeltaClient("https://fake.delta", TRADE, transport=fake, backoff_base_s=0.01)
    yield fake, client
    await client.aclose()


def make_agent(pg_pool, bus, client, **kw):
    pc = ProductCache()
    pc.load(PRODUCTS)
    kw.setdefault("lookup_delay_s", 0.01)
    kw.setdefault("kill_settle_s", 0.01)
    return ExecutionAgent(pg_pool, bus, client, products=pc, **kw)


async def approved(pg_pool, intent: OrderIntent) -> uuid.UUID:
    store = IntentStore(pg_pool)
    rec, _ = await store.insert(intent)
    assert await store.transition(rec.intent.id, Status.PENDING_RISK, Status.APPROVED)
    return rec.intent.id


def limit_buy(size=1, price="49000.04"):
    return OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="buy", size=size,
                              limit_price=price)  # fmt: skip


async def test_stale_approved_entry_expires_but_a_close_still_goes(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    old = "UPDATE order_intents SET updated_at = now() - interval '5 minutes' WHERE id = $1"
    iid = await approved(pg_pool, limit_buy())
    await pg_pool.execute(old, iid)
    assert await agent.execute(iid) is Status.FAILED
    assert "expired" in (await agent.intents.get(iid)).error and not fake.placed()
    fresh = await approved(pg_pool, limit_buy())
    assert await agent.execute(fresh) is Status.DONE
    # a stale close is still sent: getting out never expires
    close = await approved(pg_pool, OrderIntent.create("manual", Action.CANCEL_ALL, "BTCUSD"))
    await pg_pool.execute(old, close)
    assert await agent.execute(close) is Status.DONE
    assert not fake.open_orders()


async def test_place_limit_order(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.DONE
    [body] = fake.placed()
    assert body["limit_price"] == "49000" and body["order_type"] == "limit_order"
    assert len(body["client_order_id"]) == 32
    assert fake.unsigned_requests == 0
    row = await pg_pool.fetchrow("SELECT state, origin, intent_id FROM orders")
    assert (row["state"], row["origin"], row["intent_id"]) == ("open", "manual", iid)
    rec = await agent.intents.get(iid)
    assert rec.result["order"]["state"] == "open"
    assert [d["status"] for _, _, d in await bus.read(OUTCOMES)] == ["done"]


async def test_redelivery_and_concurrency_send_one_order(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    other = make_agent(pg_pool, bus, client)  # a second instance racing the first
    iid = await approved(pg_pool, limit_buy())
    results = await asyncio.gather(agent.execute(iid), other.execute(iid), agent.execute(iid))
    assert Status.DONE in results
    assert len(fake.placed()) == 1


async def test_timeout_after_accept_is_recovered_not_resent(pg_pool, bus, exch):
    fake, client = exch
    fake.faults.append(("POST", "/v2/orders", "timeout_after_accept"))
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.DONE
    assert len(fake.placed()) == 1  # looked up by client_order_id, not resent
    rec = await agent.intents.get(iid)
    assert "recovered" in rec.result
    assert await pg_pool.fetchval("SELECT count(*) FROM orders") == 1


async def test_timeout_before_arrival_is_unknown_and_not_resent(pg_pool, bus, exch):
    fake, client = exch
    fake.faults.append(("POST", "/v2/orders", "timeout_before"))
    agent = make_agent(pg_pool, bus, client, lookup_attempts=2)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.UNKNOWN
    assert len(fake.placed()) == 1 and not fake.orders
    rec = await agent.intents.get(iid)
    assert "NOT resent" in rec.error
    alerts = await bus.read(ALERTS)
    assert alerts and alerts[0][1] == "execution.unknown_outcome"


async def test_5xx_after_accept_is_recovered(pg_pool, bus, exch):
    fake, client = exch
    fake.faults.append(("POST", "/v2/orders", "500_after_accept"))
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.DONE
    assert len(fake.orders) == 1


async def test_exchange_rejection_fails(pg_pool, bus, exch):
    fake, client = exch
    fake.faults.append(("POST", "/v2/orders", "reject:insufficient_margin"))
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.FAILED
    rec = await agent.intents.get(iid)
    assert "insufficient_margin" in rec.error


async def test_crash_mid_submit_recovers_by_lookup(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    intent = limit_buy()
    iid = await approved(pg_pool, intent)
    # simulate: previous process moved it to submitting, sent it, then died
    await agent.intents.transition(iid, Status.APPROVED, Status.SUBMITTING)
    sent = {"product_id": 84, "side": "buy", "size": 1, "order_type": "limit_order",
            "limit_price": "49000", "client_order_id": intent.client_order_id}  # fmt: skip
    fake._place(sent)
    await agent.recover()
    assert (await agent.intents.get(iid)).status is Status.DONE
    assert len(fake.placed()) == 0  # nothing new was sent


async def test_modify_cancel_close_and_leverage(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    await agent.execute(await approved(pg_pool, limit_buy(size=2)))
    oid = next(iter(fake.orders))

    mod = OrderIntent.create("manual", Action.MODIFY, "BTCUSD", order_id=oid,
                             limit_price="49500")  # fmt: skip
    assert await agent.execute(await approved(pg_pool, mod)) is Status.DONE
    assert fake.orders[oid]["limit_price"] == "49500" and fake.orders[oid]["size"] == 2

    cancel = OrderIntent.create("manual", Action.CANCEL, "BTCUSD", order_id=oid)
    assert await agent.execute(await approved(pg_pool, cancel)) is Status.DONE
    assert fake.orders[oid]["state"] == "cancelled"
    assert await pg_pool.fetchval("SELECT state FROM orders WHERE id = $1", oid) == "cancelled"

    buy = OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="buy", size=4, kind="market")
    await agent.execute(await approved(pg_pool, buy))
    assert fake.positions["BTCUSD"] == 4
    half = OrderIntent.create("manual", Action.CLOSE_POSITION, "BTCUSD", percent=50)
    assert await agent.execute(await approved(pg_pool, half)) is Status.DONE
    assert fake.positions["BTCUSD"] == 2
    assert fake.placed()[-1]["reduce_only"] is True
    full = OrderIntent.create("manual", Action.CLOSE_POSITION, "BTCUSD")
    await agent.execute(await approved(pg_pool, full))
    assert fake.positions["BTCUSD"] == 0
    again = OrderIntent.create("manual", Action.CLOSE_POSITION, "BTCUSD")
    assert await agent.execute(await approved(pg_pool, again)) is Status.DONE
    assert (await agent.intents.get(again.id)).result["closed"] is False

    lev = OrderIntent.create("manual", Action.SET_LEVERAGE, "BTCUSD", leverage=5)
    assert await agent.execute(await approved(pg_pool, lev)) is Status.DONE
    assert fake.leverage[84] == "5"


async def test_kill_flatten_comes_from_the_database_when_the_message_is_lost(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    fake.positions = {"BTCUSD": 3}
    # the switch alone (Jarvis's kill): new risk blocked, nothing closed
    await set_kill_state(pg_pool, True, actor="jarvis", reason="calm down")
    await agent._kill_poll()
    assert fake.positions == {"BTCUSD": 3} and agent.stats["kills"] == 0
    # the owner's kill, its bus message never arrives: the poll flattens, once
    await set_kill_state(pg_pool, True, actor="owner", reason="out", flatten=True)
    await agent._kill_poll()
    assert fake.positions == {"BTCUSD": 0} and agent.stats["kills"] == 1
    assert not (await get_kill_state(pg_pool)).flatten_wanted
    fake.positions = {"BTCUSD": 2}  # opened by hand on Delta afterwards: left alone
    await agent._kill_poll()
    assert fake.positions == {"BTCUSD": 2} and agent.stats["kills"] == 1


async def test_kill_cancels_and_flattens(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    fake.positions = {"BTCUSD": 3, "ETHUSD": -5}
    fake.external_order("BTCUSD", "buy", 1, "40000")
    await agent.execute(await approved(pg_pool, limit_buy()))
    report = await agent.kill("drill")
    assert report["flat"]
    assert not fake.open_orders()
    assert fake.positions == {"BTCUSD": 0, "ETHUSD": 0}
    closes = [b for b in fake.placed() if b.get("reduce_only")]
    assert {(b["product_symbol"], b["side"], b["size"]) for b in closes} == {
        ("BTCUSD", "sell", 3), ("ETHUSD", "buy", 5),
    }  # fmt: skip
    assert await pg_pool.fetchval("SELECT count(*) FROM audit_log WHERE action='kill.execute'")


async def test_approved_intent_blocked_if_kill_hit_after_approval(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    await set_kill_state(pg_pool, True, actor="t")
    assert await agent.execute(iid) is Status.FAILED
    assert not fake.placed()


async def test_exchange_deadman_cancels_when_acks_stop(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client, heartbeat_ttl_ms=200)
    await agent.register_deadman()
    assert agent.deadman_registered
    assert fake.heartbeat["config"] == [{"action": "cancel_orders", "unhealthy_count": 1}]
    assert fake.heartbeat["impact"] == "contracts"
    await agent.execute(await approved(pg_pool, limit_buy()))
    assert len(fake.open_orders()) == 1
    assert not fake.check_heartbeat()  # still within TTL
    await asyncio.sleep(0.3)  # agent "loses connection": no acks
    assert fake.check_heartbeat()
    assert not fake.open_orders() and fake.deadman_cancels == 1


async def test_deadman_error_reported_in_health_and_cleared(pg_pool, bus, exch):
    _, client = exch
    agent = make_agent(pg_pool, bus, client)
    real = agent.rest.create_heartbeat

    async def boom(body):  # type: ignore[no-untyped-def]
        raise RuntimeError("Delta API error 401 on /v2/heartbeat/create: Signature Mismatch")

    agent.rest.create_heartbeat = boom  # type: ignore[method-assign]
    await agent.register_deadman()
    h = agent.health()
    assert h["deadman_registered"] is False and "Signature Mismatch" in h["deadman_error"]
    agent.rest.create_heartbeat = real  # type: ignore[method-assign]
    await agent.register_deadman()
    h = agent.health()
    assert h["deadman_registered"] is True and h["deadman_error"] is None


async def test_local_deadman_cancels_when_bus_lost(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client, local_deadman_s=0.1)
    await agent.execute(await approved(pg_pool, limit_buy()))
    await asyncio.sleep(0.15)  # no successful bus reads since construction
    await agent._local_deadman_check()
    assert not fake.open_orders()
    assert agent.stats["local_deadman_fired"] == 1
    await agent._local_deadman_check()  # fires once per outage
    assert agent.stats["local_deadman_fired"] == 1


async def test_bus_ping_keeps_the_deadman_quiet_during_a_slow_order(pg_pool, bus, exch):
    _, client = exch
    agent = make_agent(pg_pool, bus, client, local_deadman_s=0.1)
    await asyncio.sleep(0.15)  # the consume loop is busy with one order, the bus is fine
    await agent._bus_ping()
    await agent._local_deadman_check()
    assert agent.stats["local_deadman_fired"] == 0


async def test_run_loop_consumes_approved_and_kill(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client, health_interval_s=0.1)
    task = asyncio.create_task(agent.run())
    try:
        iid = await approved(pg_pool, limit_buy())
        await bus.publish_json(APPROVED, "intent", {"intent_id": str(iid)})
        for _ in range(50):
            if (await agent.intents.get(iid)).status is Status.DONE:
                break
            await asyncio.sleep(0.05)
        assert (await agent.intents.get(iid)).status is Status.DONE
        assert fake.heartbeat is not None  # dead-man registered at startup

        # a kill message while the switch is off (read late, after a release): nothing happens
        await bus.publish_json(CONTROL, "kill", {"reason": "old"})
        await asyncio.sleep(0.4)
        assert fake.open_orders()
        await set_kill_state(pg_pool, True, actor="t", reason="test", flatten=True)
        await bus.publish_json(CONTROL, "kill", {"reason": "test"})
        for _ in range(50):
            if not fake.open_orders():
                break
            await asyncio.sleep(0.05)
        assert not fake.open_orders()
        health = await bus.health("execution")
        assert health["deadman_registered"] is True
    finally:
        agent.stop()
        await task


async def ran(agent, seconds=0.3, before_stop=None):
    """The agent runs, then stops as for an update (SIGTERM)."""
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(seconds)
    if before_stop:
        await before_stop()
    agent.stop()
    await asyncio.wait_for(task, 20)


async def test_a_restart_keeps_the_orders_and_arms_the_deadman_again(pg_pool, bus, exch):
    fake, client = exch
    fake.external_order("BTCUSD", "buy", 1, "49000")
    await ran(make_agent(pg_pool, bus, client, heartbeat_ttl_ms=600))
    assert fake.heartbeat_expires_at is None
    assert not fake.check_heartbeat(time.monotonic() + 3600)  # a long update: nothing fires
    assert fake.open_orders()
    armed = []

    async def look():
        armed.append(fake.heartbeat_expires_at)

    await ran(make_agent(pg_pool, bus, client, heartbeat_ttl_ms=600), before_stop=look)
    assert armed[0] is not None and fake.open_orders()


async def test_a_last_ack_never_arrives_after_the_switch_off(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client, heartbeat_ttl_ms=300)
    real, sent = client.ack_heartbeat, []

    async def slow(hid, ttl):
        await asyncio.sleep(0.1)
        r = await real(hid, ttl)
        sent.append(ttl)
        return r

    client.ack_heartbeat = slow
    await ran(agent, 0.45)
    assert sent[-1] == 0 and len(sent) > 2 and fake.heartbeat_expires_at is None


async def test_a_crash_leaves_60_seconds():
    """The defaults, and the compose file that overrides an older .env with 30."""
    from pathlib import Path

    from engine.common.config import Settings

    f = Settings.model_fields
    assert f["exec_heartbeat_ttl_ms"].default == 60_000
    assert f["exec_local_deadman_s"].default == 60
    compose = (Path(__file__).parents[3] / "infra/docker-compose.yml").read_text()
    assert 'EXEC_HEARTBEAT_TTL_MS: "60000"' in compose and 'EXEC_LOCAL_DEADMAN_S: "60"' in compose


async def test_the_deadman_stays_on_when_it_must(pg_pool, bus, exch):
    fake, client = exch
    agent = make_agent(pg_pool, bus, client)
    await agent.register_deadman()
    # a kill switch that still has to flatten
    await set_kill_state(pg_pool, True, actor="t", reason="test", flatten=True)
    assert not await agent.pause_deadman() and fake.heartbeat_expires_at is not None
    await set_kill_state(pg_pool, False, actor="t", reason="test")
    # the bus is lost
    agent._bus_ok_at -= 3600
    assert not await agent.pause_deadman() and fake.heartbeat_expires_at is not None
    agent._bus_ok()
    assert await agent.pause_deadman() and fake.heartbeat_expires_at is None


async def test_delta_refuses_the_switch_off_and_the_owner_is_told(pg_pool, bus, exch):
    _, client = exch
    agent = make_agent(pg_pool, bus, client)
    await agent.register_deadman()

    async def boom(hid, ttl):
        raise RuntimeError("Delta API error 503")

    client.ack_heartbeat = boom
    told = []

    async def alert(kind, data):
        told.append((kind, data["body"]))

    agent._alert = alert
    assert not await agent.pause_deadman()
    ((kind, body),) = told
    assert kind == "deadman.pause_failed" and "Check your stops" in body


async def test_trade_key_required(pg_pool, bus):
    from engine.common.delta.errors import TradePermissionError

    read = DeltaCredentials(KeyKind.READ, "k", "s")
    async with DeltaClient("https://fake.delta", read, transport=FakeDelta()) as c:
        with pytest.raises(TradePermissionError):
            await c.place_order({"product_id": 84})


async def test_db_projection_failure_does_not_strand_intent(pg_pool, bus, exch, monkeypatch):
    """Live demo bug: the order was accepted but recording it failed, so the intent stayed
    `submitting` forever. Now the intent completes and reconciliation repairs the row."""
    import engine.agents.execution.agent as mod

    async def boom(*a, **kw):
        raise ValueError("bad field from exchange")

    fake, client = exch
    monkeypatch.setattr(mod, "upsert_order", boom)
    agent = make_agent(pg_pool, bus, client)
    iid = await approved(pg_pool, limit_buy())
    assert await agent.execute(iid) is Status.DONE
    assert len(fake.placed()) == 1
    assert agent.stats["errors"] == 1
