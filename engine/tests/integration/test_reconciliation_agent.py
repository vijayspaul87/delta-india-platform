"""Reconciliation agent: external orders, stale orders, position mismatch -> alert -> kill."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from engine.agents.reconciliation.agent import ReconciliationAgent
from engine.common.delta.client import DeltaClient
from engine.common.secrets import DeltaCredentials, KeyKind
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.models import Action, OrderIntent, Status
from engine.common.trading.streams import ALERTS, CONTROL
from engine.tests.fakes.fake_delta import FakeDelta

READ = DeltaCredentials(KeyKind.READ, "read-key", "read-secret")


@pytest.fixture
async def exch():
    fake = FakeDelta()
    client = DeltaClient("https://fake.delta", READ, transport=fake)
    yield fake, client
    await client.aclose()


async def test_external_order_detected_and_closed_later(pg_pool, bus, exch):
    fake, client = exch
    agent = ReconciliationAgent(pg_pool, bus, client)
    ext = fake.external_order("BTCUSD", "buy", 2, "45000")
    report = await agent.cycle()
    assert report["orders"]["external_new"] == 1
    row = await pg_pool.fetchrow("SELECT origin, state FROM orders WHERE id = $1", ext["id"])
    assert (row["origin"], row["state"]) == ("external", "open")
    # cancelled on the web UI: recon fetches its final state
    ext["state"] = "cancelled"
    ext["updated_at"] = "2099-01-01T00:00:00Z"  # ISO, as the live API returns
    report = await agent.cycle()
    assert report["orders"]["closed"] == 1
    st = await pg_pool.fetchval("SELECT state FROM orders WHERE id = $1", ext["id"])
    assert st == "cancelled"
    assert (
        await pg_pool.fetchval(
            "SELECT count(*) FROM audit_log WHERE action = 'order.external_detected'"
        )
        == 1
    )


async def test_platform_order_keeps_origin(pg_pool, bus, exch):
    fake, client = exch
    intent = OrderIntent.create("ema_cross", Action.PLACE, "BTCUSD", side="sell", size=1,
                                limit_price="55000")  # fmt: skip
    await IntentStore(pg_pool).insert(intent)
    fake._place({"product_symbol": "BTCUSD", "side": "sell", "size": 1,
                 "order_type": "limit_order", "limit_price": "55000",
                 "client_order_id": intent.client_order_id})  # fmt: skip
    agent = ReconciliationAgent(pg_pool, bus, client)
    report = await agent.cycle()
    assert report["orders"]["external_new"] == 0
    assert await pg_pool.fetchval("SELECT origin FROM orders") == "ema_cross"


async def test_wallet_snapshot_includes_unrealized_pnl(pg_pool, bus, exch):
    fake, client = exch
    fake.positions = {"BTCUSD": 2, "ETHUSD": -1}
    fake.upnl = {"BTCUSD": Decimal("-30.5"), "ETHUSD": Decimal("10")}
    await ReconciliationAgent(pg_pool, bus, client).cycle()
    row = await pg_pool.fetchrow("SELECT balance, equity FROM wallet_snapshots WHERE asset='USD'")
    assert row["balance"] == 1000 and row["equity"] == Decimal("979.5")


async def test_position_mismatch_alerts_then_kills(pg_pool, bus, exch):
    fake, client = exch
    agent = ReconciliationAgent(pg_pool, bus, client, alert_after=2, kill_after=3)
    assert (await agent.cycle())["positions"]["in_sync"]
    for n in range(1, 4):
        # position keeps changing on the exchange with no WS update reaching us
        fake.positions["BTCUSD"] = fake.positions.get("BTCUSD", 0) + 1
        r = await agent.cycle()
        assert r["positions"]["streak"] == n
        # the DB is always corrected to the exchange truth
        assert await pg_pool.fetchval("SELECT size FROM positions WHERE symbol='BTCUSD'") == n
    alerts = [k for _, k, _ in await bus.read(ALERTS)]
    assert alerts.count("recon.mismatch") == 1 and "kill.auto" in alerts
    state = await get_kill_state(pg_pool)
    assert state.active and "mismatch" in state.reason
    assert [k for _, k, _ in await bus.read(CONTROL)] == ["kill"]


async def test_transient_mismatch_resets(pg_pool, bus, exch):
    fake, client = exch
    agent = ReconciliationAgent(pg_pool, bus, client, alert_after=2)
    fake.positions["BTCUSD"] = 1
    assert (await agent.cycle())["positions"]["streak"] == 1
    assert (await agent.cycle())["positions"]["in_sync"]  # DB caught up
    assert agent.mismatch_streak == 0
    assert not await bus.read(ALERTS)


async def test_ws_events_project_into_tables(pg_pool, bus, exch):
    _, client = exch
    agent = ReconciliationAgent(pg_pool, bus, client)
    await agent.apply_event("order_update", {
        "order_id": 77, "symbol": "BTCUSD", "product_id": 84, "client_order_id": None,
        "side": "buy", "size": "3", "unfilled_size": "3", "state": "open",
        "limit_price": "48000", "average_fill_price": None, "ts_us": 10, "raw": {},
    })  # fmt: skip
    # an older update must not overwrite a newer one
    await agent.apply_event("order_update", {
        "order_id": 77, "symbol": "BTCUSD", "side": "buy", "size": "3", "unfilled_size": "0",
        "state": "closed", "ts_us": 20, "raw": {},
    })  # fmt: skip
    await agent.apply_event("order_update", {
        "order_id": 77, "symbol": "BTCUSD", "side": "buy", "size": "3", "unfilled_size": "3",
        "state": "open", "ts_us": 15, "raw": {},
    })  # fmt: skip
    assert await pg_pool.fetchval("SELECT state FROM orders WHERE id = 77") == "closed"
    await agent.apply_event("position_update", {"symbol": "BTCUSD", "product_id": 84,
                                                "size": "3", "raw": {}})  # fmt: skip
    assert await pg_pool.fetchval("SELECT size FROM positions") == 3
    fill = {"fill_id": "f1", "order_id": 77, "symbol": "BTCUSD", "side": "buy", "size": "3",
            "price": "48000", "ts_us": 1_700_000_000_000_000}  # fmt: skip
    await agent.apply_event("fill", fill)
    await agent.apply_event("fill", fill)  # duplicate delivery
    assert await pg_pool.fetchval("SELECT count(*) FROM fills") == 1
    assert await pg_pool.fetchval("SELECT origin FROM fills") == "external"


async def test_unknown_intents_settled(pg_pool, bus, exch):
    fake, client = exch
    store = IntentStore(pg_pool)
    found = OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="buy", size=1,
                               limit_price="49000")  # fmt: skip
    lost = OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="buy", size=1,
                              limit_price="49000")  # fmt: skip
    for i in (found, lost):
        await store.insert(i)
        await pg_pool.execute(
            "UPDATE order_intents SET status = 'unknown', updated_at = $2 WHERE id = $1",
            i.id, datetime.now(UTC) - timedelta(minutes=5),
        )  # fmt: skip
    fake._place({"product_symbol": "BTCUSD", "side": "buy", "size": 1,
                 "order_type": "limit_order", "limit_price": "49000",
                 "client_order_id": found.client_order_id})  # fmt: skip
    agent = ReconciliationAgent(pg_pool, bus, client, unknown_grace_s=60)
    assert (await agent.cycle())["unknown_settled"] == 2
    assert (await store.get(found.id)).status is Status.DONE
    lost_rec = await store.get(lost.id)
    assert lost_rec.status is Status.FAILED and "never placed" in lost_rec.error
    assert uuid.UUID(str(found.id))


async def test_missed_fills_are_backfilled_from_rest_without_duplicates(pg_pool, bus, exch):
    fake, client = exch
    now = datetime.now(UTC)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")  # noqa: E731
    # one fill the WebSocket already stored (its id differs from the REST id)
    await pg_pool.execute(
        "INSERT INTO fills (fill_id, order_id, symbol, side, size, price, role, ts)"
        " VALUES ('ws-1', 501, 'BTCUSD', 'buy', 2, 50000, 'taker', $1)",
        now - timedelta(minutes=5),
    )
    fake.fills = [
        {"id": "aa01", "order_id": "501", "product_symbol": "BTCUSD", "side": "buy",
         "size": "2", "price": "50000", "role": "taker", "fill_type": "normal",
         "created_at": iso(now - timedelta(minutes=5) + timedelta(milliseconds=300))},
        {"id": "aa02", "order_id": "502", "product_symbol": "BTCUSD", "side": "sell",
         "size": "2", "price": "50100", "role": "taker", "fill_type": "normal",
         "created_at": iso(now - timedelta(minutes=1)),
         "meta_data": {"new_position": {"size": 0}}},
    ]  # fmt: skip
    agent = ReconciliationAgent(pg_pool, bus, client)
    assert await agent.backfill_fills() == 1
    rows = await pg_pool.fetch("SELECT fill_id, side, position_after FROM fills ORDER BY ts")
    assert [(r["fill_id"], r["side"]) for r in rows] == [("ws-1", "buy"), ("aa02", "sell")]
    assert rows[1]["position_after"] == 0
    assert await agent.backfill_fills() == 0  # idempotent
    report = await agent.cycle()  # first cycle runs the backfill too
    assert report["fills_backfilled"] == 0
