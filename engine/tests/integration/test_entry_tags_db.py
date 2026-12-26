"""Entry tags stored for every filled trade, the board and Jarvis's tool; trades() totals; the
position-risk warning."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.agents.setups.bot import open_paper_trade
from engine.analysis import entrytags as E
from engine.common.trading.guard import PositionGuard
from engine.common.trading.limits import LimitStore
from engine.jarvis import tools as T

NOW = datetime.now(UTC).replace(second=0, microsecond=0)


async def add(pool, n, **kw):
    r = {"side": "sell", "r": -1.0, "result": "sl", "tags": None, "strategy": f"s{n}"} | kw
    await pool.execute(
        "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry, stop_loss,"
        " take_profit, risk_usd, opened_at, filled_at, closed_at, result, r_mult, tags) VALUES"
        " ($1, $2, 'BTCUSD', $3, 'paper', 1, 1000, 1000, 900, 20, $4, $4, $5, $6, $7, $8::jsonb)",
        f"t{n}", r["strategy"], r["side"], NOW - timedelta(hours=5),
        NOW - timedelta(minutes=n + 1), r["result"], r["r"], r["tags"],
    )  # fmt: skip


async def test_trades_are_tagged_from_candles_known_at_the_entry(pg_pool):
    await pg_pool.execute("DELETE FROM bot_trades")
    start = NOW - timedelta(days=45)
    await pg_pool.execute(  # 5-minute-spaced 1m candles, rising: the 4h trend is up
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) SELECT 'BTCUSD', '1m', false, $1::timestamptz + make_interval(mins => i * 5),"
        " 800 + i * 0.015, 803 + i * 0.015, 797 + i * 0.015, 800 + i * 0.015, 1, 'test'"
        " FROM generate_series(0, 12900) i",
        start,
    )
    await add(pg_pool, 1)
    await add(pg_pool, 2, result="cancelled", r=None)
    assert await E.tag_new(pg_pool) == 1  # a cancelled limit is not a trade
    assert await E.tag_new(pg_pool) == 0  # once
    b = await E.board(pg_pool, 90)
    g = {x["tag"]: x for x in b["tags"]}
    assert b["trades"] == 1 and g["counter_4h"]["n"] == 1 and g["counter_4h"]["verdict"] == "few"


async def test_board_verdict_and_jarvis_reads_it(pg_pool, bus):
    await pg_pool.execute("DELETE FROM bot_trades")
    for i in range(20):
        await add(pg_pool, i, tags='{"counter_4h": true}')
        await add(pg_pool, 100 + i, tags='{"counter_4h": false}', r=0.5, result="tp")
    c = T.Ctx(pg_pool, bus, None)
    _, out, _ok = await T.run_tool(c, "entry_tags", {})
    assert "against the 4h trend: -1.00R over 20; the others +0.50R over 20: clearly worse" in out
    # trades(): the totals cover all 40, not only the 25 listed
    _, out, _ok = await T.run_tool(c, "trades", {"days": 3, "symbol": "BTCUSD"})
    assert out.startswith("40 closed trades in 3 days") and "20 won; total -10.00R" in out
    assert "The newest 25:" in out


async def test_a_trade_with_the_entry_as_target_is_refused(pg_pool, bus):
    x = Decimal
    args = (pg_pool, bus, "mtf_trend", "BTCUSD", "sell", 1)
    assert await open_paper_trade(*args, x(100), x(105), x(100), "bad1") is None
    assert await open_paper_trade(*args, x(100), x(100), x(90), "bad2") is None


async def test_a_position_past_the_cap_warns_once_and_again_when_it_grows(pg_pool, bus):
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, state, contract_type, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'live', 'perpetual_futures', 0.5, 0.001,"
        ' \'{"id": 84, "symbol": "BTCUSD", "contract_value": "0.001"}\')'
        " ON CONFLICT (id) DO UPDATE SET raw = EXCLUDED.raw, contract_value = 0.001"
    )
    await pg_pool.execute(
        "INSERT INTO wallet_snapshots (asset, equity, ts, raw) VALUES ('USD', 1000, now(), '{}')"
    )
    await pg_pool.execute(
        "INSERT INTO positions (symbol, product_id, size, entry_price, raw)"
        " VALUES ('BTCUSD', 84, -3900, 45000, '{}')"
    )
    guard = PositionGuard(pg_pool, bus, grace_s=10**9)

    async def alerts():
        rows = await bus.redis.xrange(bus.prefix + "alerts")
        return [v for _, f in rows for v in f.values() if b"position is too big" in v]

    await guard.check(now=1)
    await guard.check(now=2)
    (a,) = await alerts()
    # no stop: 0.5 % of 45,000 = 225 points x 3.9 BTC = $877.50 of $1,000
    assert b"loses 88% of your account" in a and b"44 contracts would fit" in a
    await pg_pool.execute("UPDATE positions SET size = -5000")
    await guard.check(now=3)
    assert len(await alerts()) == 2
    await LimitStore(pg_pool).set("position_risk_mode", "off", actor="t")
    await pg_pool.execute("UPDATE positions SET size = -9000")
    await guard.check(now=4)
    assert len(await alerts()) == 2
