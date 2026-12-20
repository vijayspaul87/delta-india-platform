"""Trailing stops: your positions only when you asked (break-even, then ATR behind the best),
live bot trades by the global switch, all as a MODIFY of the stop order through Risk ->
Execution; positions a strategy holds are left alone."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common import jsonx
from engine.common.trading.limits import LimitStore, RiskLimits
from engine.common.trading.trail import TrailManager, current_atr, order_trail_stop, trail_stop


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


async def wish(pool, side=1, seen_open=False, age_days=0):
    await pool.execute(
        "INSERT INTO trail_wanted (symbol, side, set_by, set_at, seen_open)"
        " VALUES ('BTCUSD', $1, 'user:vijay', now() - make_interval(days => $2), $3)",
        side,
        age_days,
        seen_open,
    )


async def first_sight(pool, tm, now):
    assert await tm.check() == []  # first sight: remembers the first stop (1R = 300)
    await pool.execute("UPDATE trail_state SET seen = $1", now - timedelta(minutes=100))


async def test_your_position_trails_only_when_you_asked(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    tm = TrailManager(pg_pool, bus)
    assert await tm.check() == [] and await tm.check() == []  # you did not tick "Trail stop"
    assert await pg_pool.fetchval("SELECT count(*) FROM trail_state") == 0
    await wish(pg_pool)
    await first_sight(pg_pool, tm, now)
    (m,) = await tm.check()
    a = await current_atr(pg_pool, "BTCUSD", 15)
    gap = max(2 * a, D(150))  # 2 x ATR(15m), never under half the first risk (300 / 2)
    expected = (D(55050) - gap) // D("0.5") * D("0.5")
    assert D(m["to"]) == expected and m["why"] == "trail"
    (p,) = await modifies(pg_pool)
    assert p["order_id"] == 7 and D(p["stop_price"]) == expected
    assert await tm.check() == []  # same stop: no repeat
    w = await pg_pool.fetchrow("SELECT * FROM trail_wanted")
    assert w["seen_open"] is True


async def test_your_wish_works_with_the_global_switch_off(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    await LimitStore(pg_pool).set("trailing_stop", False, actor="test")
    await wish(pg_pool)
    tm = TrailManager(pg_pool, bus)
    await first_sight(pg_pool, tm, now)
    assert len(await tm.check()) == 1


async def test_never_past_the_price(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    await wish(pg_pool)
    tm = TrailManager(pg_pool, bus)
    await first_sight(pg_pool, tm, now)
    # the price fell back to 50,100 since the run up: a stop up there would fill at once
    await pg_pool.execute(
        "INSERT INTO mark_prices (symbol, ts, price) VALUES ('BTCUSD', now(), 50100)"
    )
    assert await tm.check() == [] and await modifies(pg_pool) == []


async def test_a_wish_waits_for_the_fill_and_ends_with_the_position(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    tm = TrailManager(pg_pool, bus)
    await pg_pool.execute("DELETE FROM positions")
    await wish(pg_pool)  # a resting limit order with "Trail stop": not filled yet
    await tm.check()
    assert await pg_pool.fetchval("SELECT count(*) FROM trail_wanted") == 1
    await pg_pool.execute(
        "INSERT INTO positions (symbol, product_id, size, entry_price, raw)"
        " VALUES ('BTCUSD', 84, 1000, 50000, '{}')"
    )
    await tm.check()  # filled: now it is that position's
    assert await pg_pool.fetchval("SELECT seen_open FROM trail_wanted") is True
    await pg_pool.execute("UPDATE positions SET size = -1000")  # turned around: a new position
    await tm.check()
    assert await pg_pool.fetchval("SELECT count(*) FROM trail_wanted") == 0
    await wish(pg_pool, side=1, age_days=8)  # never filled in a week: dropped
    await pg_pool.execute("DELETE FROM positions")
    await tm.check()
    assert await pg_pool.fetchval("SELECT count(*) FROM trail_wanted") == 0


async def test_live_bot_trades_keep_the_global_rule(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    await pg_pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id) VALUES ('live', 'ob_retest', 'BTCUSD', 'buy', 1000,"
        " 50000,"
        " 49700, 51000, 300, 'x1')"
    )
    tm = TrailManager(pg_pool, bus)
    await first_sight(pg_pool, tm, now)
    (m,) = await tm.check()
    a = await current_atr(pg_pool, "BTCUSD", 30)
    expected = (D(55050) - 10 * a) // D("0.5") * D("0.5")
    assert D(m["to"]) == expected


async def test_strategy_positions_and_the_switch(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await setup_world(pg_pool, now)
    await pg_pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id) VALUES ('live', 'ob_retest', 'BTCUSD', 'buy', 1000,"
        " 50000,"
        " 49700, 51000, 300, 'x1')"
    )
    await wish(pg_pool)
    tm = TrailManager(pg_pool, bus)
    await tm.check()
    await pg_pool.execute("UPDATE trail_state SET seen = $1", now - timedelta(minutes=100))
    # a live strategy holds BTCUSD: the strategy runner trails it, not this (even when asked)
    await pg_pool.execute(
        "INSERT INTO strategy_state (name, state) VALUES ('ob_zones_7m', $1::jsonb)",
        jsonx.dumps({"symbol": "BTCUSD", "phase": "open", "paper": False}).decode(),
    )
    assert await tm.check() == []
    await pg_pool.execute("DELETE FROM strategy_state")
    await pg_pool.execute("DELETE FROM trail_wanted")
    # the global switch off: the bot trade does not trail
    await LimitStore(pg_pool).set("trailing_stop", False, actor="test")
    assert await tm.check() == [] and await modifies(pg_pool) == []


def test_your_trail_rule() -> None:
    lim = RiskLimits()  # break-even at +1R, trail 2 ATR from +1.5R, at least 0.5R behind
    args = (D(50000), D(49700))  # entry, first stop: R = 300
    assert order_trail_stop(True, *args, D(50250), D(49700), D(50), lim) is None  # under 1R
    # +1.2R: break-even plus fees (0.1 % of 50,000 = 50)
    assert order_trail_stop(True, *args, D(50360), D(49700), D(50), lim) == (D(50050), "break-even")
    # +2R, ATR 50: 2 ATR = 100 is under half the risk (150), so 150 behind the best
    assert order_trail_stop(True, *args, D(50600), D(49700), D(50), lim) == (D(50450), "trail")
    # +3R, ATR 200: 400 behind
    assert order_trail_stop(True, *args, D(50900), D(49700), D(200), lim) == (D(50500), "trail")
    # never backwards, and the better of break-even and the trail wins
    assert order_trail_stop(True, *args, D(50900), D(50600), D(200), lim) is None
    assert order_trail_stop(True, *args, D(50460), D(49700), D(400), lim) == (
        D(50050),
        "break-even",
    )
    # a short mirrors it
    assert order_trail_stop(False, D(50000), D(50300), D(49100), D(50300), D(200), lim) == (
        D(49500),
        "trail",
    )
    # break-even step off (0): nothing until the trail starts
    no_be = RiskLimits(order_trail_be_r=D(0))
    assert order_trail_stop(True, *args, D(50360), D(49700), D(50), no_be) is None
