"""A refused close is sent again, then alerted (engine/common/trading/closes.py)."""

from engine.common.trading.closes import MAX_RETRIES, retry_failed_close
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.streams import ALERTS, submit_intent

KEY = "autopilot:7:close"


async def _closes(pool):
    return await pool.fetch(
        "SELECT idempotency_key, status FROM order_intents WHERE action = 'close_position'"
        " ORDER BY created_at"
    )


async def _fail_all(pool):
    await pool.execute(
        "UPDATE order_intents SET status = 'failed', error = 'mark stale',"
        " updated_at = now() - interval '1 minute'"
    )


async def test_refused_close_is_retried_then_alerted(pg_pool, bus):
    async def again() -> str:
        return await retry_failed_close(
            pg_pool, bus, origin="autopilot", actor="t", symbol="BTCUSD", key=KEY, who="ap:7"
        )

    assert await again() == "wait"  # no close asked yet
    first = OrderIntent.create("autopilot", Action.CLOSE_POSITION, "BTCUSD", idempotency_key=KEY)
    await submit_intent(pg_pool, bus, first, actor="t")
    assert await again() == "wait"  # under way
    for i in range(1, MAX_RETRIES + 1):
        await _fail_all(pg_pool)
        assert await again() == "retried"
        assert (await _closes(pg_pool))[-1]["idempotency_key"] == f"{KEY}:r{i}"
        assert await again() == "wait"  # the new one is under way
    await _fail_all(pg_pool)
    await bus.ensure_group(ALERTS, "t")
    assert await again() == "gave_up"
    assert len(await _closes(pg_pool)) == MAX_RETRIES + 1
    got = await bus.read_group("t", "c", [ALERTS], block_ms=200)
    assert [k for _, _, k, _ in got] == ["close.failed"]
    assert got[0][3]["severity"] == "critical" and "by hand" in got[0][3]["note"]


async def test_a_fresh_refusal_waits_before_the_retry(pg_pool, bus):
    first = OrderIntent.create("autopilot", Action.CLOSE_POSITION, "BTCUSD", idempotency_key=KEY)
    await submit_intent(pg_pool, bus, first, actor="t")
    await pg_pool.execute("UPDATE order_intents SET status = 'rejected', updated_at = now()")
    did = await retry_failed_close(
        pg_pool, bus, origin="autopilot", actor="t", symbol="BTCUSD", key=KEY, who="ap:7"
    )
    assert did == "wait" and len(await _closes(pg_pool)) == 1
