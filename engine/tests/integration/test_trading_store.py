"""Trading schema: intents idempotency, single-winner transitions, kill switch, limits, audit."""

import asyncio

import asyncpg
import pytest

from engine.common.trading.audit import audit
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state, set_kill_state
from engine.common.trading.limits import LimitStore, RiskLimits
from engine.common.trading.models import Action, OrderIntent, Side, Status


def _place(key: str | None = None) -> OrderIntent:
    return OrderIntent.create(
        "manual", Action.PLACE, "BTCUSD", idempotency_key=key,
        side=Side.BUY, size=1, kind="limit", limit_price="50000",
    )  # fmt: skip


async def test_double_submit_is_one_intent(pg_pool):
    store = IntentStore(pg_pool)
    first, created1 = await store.insert(_place("k-1"))
    second, created2 = await store.insert(_place("k-1"))  # new UUID + coid, same key
    assert created1 and not created2
    assert second.intent.id == first.intent.id
    assert second.intent.client_order_id == first.intent.client_order_id
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 1


async def test_intents_without_key_are_distinct(pg_pool):
    store = IntentStore(pg_pool)
    await store.insert(_place())
    await store.insert(_place())
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 2


async def test_transition_has_single_winner(pg_pool):
    store = IntentStore(pg_pool)
    rec, _ = await store.insert(_place("k-2"))
    assert await store.transition(rec.intent.id, Status.PENDING_RISK, Status.APPROVED)
    wins = await asyncio.gather(
        *[store.transition(rec.intent.id, Status.APPROVED, Status.SUBMITTING) for _ in range(10)]
    )
    assert sum(wins) == 1
    got = await store.get(rec.intent.id)
    assert got is not None and got.status is Status.SUBMITTING
    assert got.intent.params["limit_price"] == "50000"


async def test_transition_records_reason(pg_pool):
    store = IntentStore(pg_pool)
    rec, _ = await store.insert(_place())
    ok = await store.transition(
        rec.intent.id, Status.PENDING_RISK, Status.REJECTED,
        reject_reason="max_order_size", risk_checks=[{"check": "max_order_size", "ok": False}],
    )  # fmt: skip
    assert ok
    got = await store.get(rec.intent.id)
    assert got is not None
    assert got.reject_reason == "max_order_size"
    assert got.risk_checks == [{"check": "max_order_size", "ok": False}]
    assert not await store.transition(rec.intent.id, Status.PENDING_RISK, Status.APPROVED)


async def test_kill_switch_round_trip_is_audited(pg_pool):
    assert not (await get_kill_state(pg_pool)).active
    st = await set_kill_state(pg_pool, True, actor="tester", reason="drill")
    assert st.active and st.reason == "drill"
    await set_kill_state(pg_pool, False, actor="tester")
    rows = await pg_pool.fetch("SELECT action, actor FROM audit_log ORDER BY id")
    assert [r["action"] for r in rows] == ["kill_switch.activate", "kill_switch.release"]


async def test_audit_log_is_append_only(pg_pool):
    await audit(pg_pool, "tester", "test.event", details={"x": 1})
    with pytest.raises(asyncpg.RaiseError, match="append-only"):
        await pg_pool.execute("UPDATE audit_log SET actor = 'evil'")
    with pytest.raises(asyncpg.RaiseError, match="append-only"):
        await pg_pool.execute("DELETE FROM audit_log")
    with pytest.raises(asyncpg.RaiseError, match="append-only"):
        await pg_pool.execute("TRUNCATE audit_log")
    assert await pg_pool.fetchval("SELECT count(*) FROM audit_log") == 1


async def test_limits_defaults_overrides_and_audit(pg_pool):
    ls = LimitStore(pg_pool)
    assert await ls.load("BTCUSD") == RiskLimits()
    await ls.set("max_order_size", 10, actor="tester")
    await ls.set("max_order_size", 3, actor="tester", scope="ETHUSD")
    assert (await ls.load("BTCUSD")).max_order_size == 10
    assert (await ls.load("ETHUSD")).max_order_size == 3
    with pytest.raises(ValueError, match="unknown"):
        await ls.set("nope", 1, actor="tester")
    with pytest.raises(ValueError):
        await ls.set("max_order_size", -1, actor="tester")
    n = await pg_pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'risk_limit.set'")
    assert n == 2


async def test_live_defaults_apply_only_on_production(pg_pool, monkeypatch):
    test = await LimitStore(pg_pool, live=False).load(None)
    assert test.require_stop_loss is False and test.max_leverage == 10
    live = await LimitStore(pg_pool, live=True).load("BTCUSD")
    assert live.require_stop_loss is True and live.max_order_size == 50
    assert live.max_daily_loss == 50 and live.correlation_groups["crypto_majors"]["max_notional"]
    # an owner override still wins over the live default
    await LimitStore(pg_pool, live=True).set("max_order_size", 120, actor="t")
    assert (await LimitStore(pg_pool, live=True).load(None)).max_order_size == 120
    # chosen from DELTA_ENV when not given
    monkeypatch.setenv("DELTA_ENV", "production")
    assert LimitStore(pg_pool).live is True
    monkeypatch.setenv("DELTA_ENV", "testnet")
    assert LimitStore(pg_pool).live is False
