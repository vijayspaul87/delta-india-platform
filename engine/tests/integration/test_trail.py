"""Global trailing stop: the rule, live positions (a MODIFY of the stop order through Risk ->
Execution), positions a strategy holds left alone, and the switch."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common import jsonx
from engine.common.trading.limits import LimitStore
from engine.common.trading.trail import TrailManager, current_atr, trail_stop


def test_trail_rule() -> None:
    args = (D(50000), D(49700))  # entry, first stop: R = 300
    # under 1R in profit: no trailing
    assert trail_stop(True, *args, D(50200), D(49700), D(100), D(10), D(1)) is None
    # +2R but 10 ATR (1000) behind the best is below the stop: nothing yet
    assert trail_stop(True, *args, D(50600), D(49700), D(100), D(10), D(1)) is None
    assert trail_stop(True, *args, D(51000), D(49700), D(100), D(10), D(1)) == D(50000)
    assert trail_stop(True, *args, D(51000), D(50100), D(100), D(10), D(1)) is None  # never back
    assert trail_stop(False, D(50000), D(50300), D(48000), D(50300), D(100), D(10), D(1)) == D(
        49000
    )
    assert trail_stop(True, *args, D(51000), D(49700), None, D(10), D(1)) is None


async def setup_world(pool, now):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    rows = []
    start = now - timedelta(minutes=600)
    for i in range(600):
        px = 50000 if i < 560 else 55000  # a run up in the last 40 minutes
        rows.append(("BTCUSD", start + timedelta(minutes=i), px, px + 50, px - 50, px))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'1m',false,$2,$3,$4,$5,$6,'t')",
        rows,
    )
    await pool.execute(
        "INSERT INTO positions (symbol, product_id, size, entry_price, raw)"
        " VALUES ('BTCUSD', 84, 1000, 50000, '{}')"
    )
    await pool.execute(
        "INSERT INTO orders (id, origin, symbol, side, order_type, size, state, stop_price,"
        " stop_order_type, raw) VALUES (7, 'manual', 'BTCUSD', 'sell', 'market_order', 1000,"
        " 'open', 49700, 'stop_loss_order', '{}')"
    )


async def modifies(pool):
    rows = await pool.fetch("SELECT origin, action, params FROM order_intents ORDER BY created_at")
    return [jsonx.loads(r["params"]) for r in rows if r["action"] == "modify"]


async def test_manual_position_trails_through_risk(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    tm = TrailManager(pg_pool, bus)
    assert await tm.check() == []  # first sight: remembers the first stop (1R = 300)
    st = await pg_pool.fetchrow("SELECT * FROM trail_state")
    assert st["stop0"] == 49700 and st["best"] == 50000
    # pretend the position was first seen before the run up
    await pg_pool.execute("UPDATE trail_state SET seen = $1", now - timedelta(minutes=100))
    (m,) = await tm.check()
    a = await current_atr(pg_pool, "BTCUSD", 30)
    expected = (D(55050) - 10 * a) // D("0.5") * D("0.5")
    assert D(m["to"]) == expected and expected > D(49700)
    (p,) = await modifies(pg_pool)
    assert p["order_id"] == 7 and D(p["stop_price"]) == expected
    assert await tm.check() == []  # same stop: no repeat


async def test_strategy_positions_and_the_switch(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    tm = TrailManager(pg_pool, bus)
    await tm.check()
    await pg_pool.execute("UPDATE trail_state SET seen = $1", now - timedelta(minutes=100))
    # a live strategy holds BTCUSD: the strategy runner trails it, not this
    await pg_pool.execute(
        "INSERT INTO strategy_state (name, state) VALUES ('ob_zones_7m', $1::jsonb)",
        jsonx.dumps({"symbol": "BTCUSD", "phase": "open", "paper": False}).decode(),
    )
    assert await tm.check() == []
    await pg_pool.execute("DELETE FROM strategy_state")
    # the global switch off: nothing trails
    await LimitStore(pg_pool).set("trailing_stop", False, actor="test")
    assert await tm.check() == [] and await modifies(pg_pool) == []
