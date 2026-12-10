"""Risk agent against real Postgres + Redis."""

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from engine.agents.risk.agent import RiskAgent
from engine.common.products import ProductCache
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import set_kill_state
from engine.common.trading.limits import LimitStore
from engine.common.trading.models import Action, OrderIntent, Status
from engine.common.trading.state import add_wallet_snapshot, replace_positions
from engine.common.trading.streams import APPROVED, INTENTS, submit_intent


def products() -> ProductCache:
    pc = ProductCache()
    pc.load([{"id": 84, "symbol": "BTCUSD", "tick_size": "0.1", "contract_value": "0.001",
              "notional_type": "vanilla", "state": "live"}])  # fmt: skip
    return pc


async def seed(pool, mark="50000"):
    await pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1, 'BTCUSD', $2)",
        datetime.now(UTC),
        Decimal(mark),
    )
    await add_wallet_snapshot(pool, [{"asset_symbol": "USD", "balance": "1000"}])


def place(size=1, price="50000", key=None, **kw):
    return OrderIntent.create(
        "manual", Action.PLACE, "BTCUSD", idempotency_key=key,
        side="buy", size=size, limit_price=price, **kw,
    )  # fmt: skip


async def test_approve_reject_and_forward(pg_pool, bus):
    await seed(pg_pool)
    agent = RiskAgent(pg_pool, bus, None, products=products())
    await bus.ensure_group(INTENTS, "risk")
    good, _ = await submit_intent(pg_pool, bus, place(), actor="t")
    big, _ = await submit_intent(pg_pool, bus, place(size=1000), actor="t")

    entries = await bus.read_group("risk", "t", [INTENTS], block_ms=100)
    assert len(entries) == 2
    for _, _, _, data in entries:
        await agent.handle(uuid.UUID(data["intent_id"]))

    g = await agent.intents.get(good.intent.id)
    b = await agent.intents.get(big.intent.id)
    assert g.status is Status.APPROVED and g.reject_reason is None
    assert b.status is Status.REJECTED
    assert "max_order_size" in b.reject_reason and "max_order_notional" in b.reject_reason
    approved = await bus.read(APPROVED)
    assert [d["intent_id"] for _, _, d in approved] == [str(good.intent.id)]
    actions = await pg_pool.fetch("SELECT action FROM audit_log ORDER BY id")
    assert [r["action"] for r in actions].count("risk.approve") == 1


async def test_double_submit_one_intent_one_decision(pg_pool, bus):
    await seed(pg_pool)
    agent = RiskAgent(pg_pool, bus, None, products=products())
    a, c1 = await submit_intent(pg_pool, bus, place(key="dup"), actor="t")
    b, c2 = await submit_intent(pg_pool, bus, place(key="dup"), actor="t")
    assert c1 and not c2 and a.intent.id == b.intent.id
    assert len(await bus.read(INTENTS)) == 1
    assert await agent.handle(a.intent.id) is Status.APPROVED
    assert await agent.handle(a.intent.id) is Status.APPROVED  # redelivery: no second decision
    assert len(await bus.read(APPROVED)) == 1


async def test_in_flight_approvals_count_against_limits(pg_pool, bus):
    await seed(pg_pool)
    await LimitStore(pg_pool).set("max_position_notional", 100, actor="t")  # 2 contracts
    agent = RiskAgent(pg_pool, bus, None, products=products())
    first, _ = await submit_intent(pg_pool, bus, place(size=2), actor="t")
    second, _ = await submit_intent(pg_pool, bus, place(size=1), actor="t")
    assert await agent.handle(first.intent.id) is Status.APPROVED
    assert await agent.handle(second.intent.id) is Status.REJECTED


async def test_kill_switch_and_positions(pg_pool, bus):
    await seed(pg_pool)
    await replace_positions(pg_pool, [{"product_symbol": "BTCUSD", "product_id": 84, "size": 3}])
    await set_kill_state(pg_pool, True, actor="t", reason="drill")
    agent = RiskAgent(pg_pool, bus, None, products=products())
    new, _ = await submit_intent(pg_pool, bus, place(), actor="t")
    close, _ = await submit_intent(
        pg_pool, bus, OrderIntent.create("manual", Action.CLOSE_POSITION, "BTCUSD"), actor="t"
    )
    assert await agent.handle(new.intent.id) is Status.REJECTED
    assert await agent.handle(close.intent.id) is Status.APPROVED
    rec = await agent.intents.get(new.intent.id)
    assert "kill_switch" in rec.reject_reason


async def test_stale_mark_rejects_and_sweep_picks_up_lost_publish(pg_pool, bus):
    agent = RiskAgent(pg_pool, bus, None, products=products(), sweep_min_age_s=0)
    await add_wallet_snapshot(pg_pool, [{"asset_symbol": "USD", "balance": "1000"}])
    # no mark price at all, and the intent never reaches the stream
    rec, _ = await IntentStore(pg_pool).insert(place())
    await agent.sweep()
    got = await agent.intents.get(rec.intent.id)
    assert got.status is Status.REJECTED and "mark_price" in got.reject_reason


async def test_agent_run_loop_end_to_end(pg_pool, bus):
    await seed(pg_pool)
    agent = RiskAgent(pg_pool, bus, None, products=products(), health_interval_s=0.2)
    task = asyncio.create_task(agent.run())
    try:
        rec, _ = await submit_intent(pg_pool, bus, place(), actor="t")
        for _ in range(50):
            got = await agent.intents.get(rec.intent.id)
            if got.status is not Status.PENDING_RISK:
                break
            await asyncio.sleep(0.1)
        assert got.status is Status.APPROVED
        await asyncio.sleep(0.3)  # next health publish
        health = await bus.health("risk")
        assert health is not None and health["approved"] == 1
    finally:
        agent.stop()
        await task
