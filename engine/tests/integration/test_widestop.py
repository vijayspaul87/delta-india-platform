"""Confluence with room: a four times wider stop, no target, a 1R trail; paper only."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot, no_target, paper_exit_trail
from engine.analysis import widestop as W
from engine.common import jsonx
from engine.strategies.ta import Bar

IDEA = {"side": "buy", "entry": 50_000, "stop": 49_800, "target_2r": 50_400, "time": 1}
INFO = {"taker": 0.0005}


def test_widen_both_sides():
    s, x = W.widen(IDEA)
    assert s["stop"] == 49_200 and no_target(50_000, s["target_2r"])
    assert (float(x["stop0"]), float(x["atr"]), x["mult"], x["after_r"]) == (49_200, 800, 1, 1)
    s, _ = W.widen(IDEA | {"side": "sell", "stop": 50_200})
    assert s["stop"] == 50_800 and no_target(50_000, s["target_2r"])
    assert W.widen(IDEA | {"stop": None}) is None and W.widen(IDEA | {"stop": 50_000}) is None


def test_the_lab_and_the_paper_engine_agree():
    # up 2.5R (2000 points), then back: the stop has followed to +1.5R
    path = [50_000, 50_300, 49_400, 50_800, 52_000, 51_300, 51_100, 50_000]
    bars = [Bar(60 * (i + 1), p, p, p, p, 1) for i, p in enumerate(path)]
    s, x = W.widen(IDEA)
    res, price, _ = paper_exit_trail("buy", D(50_000), D(str(s["target_2r"])), x,
                                     [(D(b.high), D(b.low)) for b in bars])  # fmt: skip
    assert (res, price) == ("trail", D(51_200))
    idea = IDEA | {"status": "confluence", "close_time": 60}
    fees = (50_000 + 51_200) * 0.0005 * 1.18 / 800
    late = idea | {"close_time": 120}  # while the first is open: not taken
    other = idea | {"status": "retest"}
    assert W.trades(bars, [idea, late, other], INFO) == [round(1.5 - fees, 4)]
    assert W.trades(bars[:3], [idea], INFO) == []  # still open at the end


async def test_paper_trade_beside_the_parent_and_pausable(pg_pool, bus):
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    a = SetupsAgent(pg_pool, bus, ["BTCUSD"], "http://x", bot=Bot(pg_pool, bus, ["BTCUSD"]))
    await a._paper_idea("confluence", "BTCUSD", IDEA)
    await a._paper_wide("BTCUSD", IDEA)
    await a._paper_wide("BTCUSD", IDEA | {"time": 2})  # one open at a time
    t = {r["strategy"]: r for r in await pg_pool.fetch("SELECT * FROM bot_trades")}
    assert set(t) == {"confluence", "confluence_wide"}
    w = t["confluence_wide"]
    assert w["mode"] == "paper" and float(w["stop_loss"]) == 49_200
    assert w["size"] <= t["confluence"]["size"]  # never more dollars at risk
    trail = jsonx.loads(w["trail"]) if isinstance(w["trail"], str) else w["trail"]
    assert float(trail["atr"]) == 800
    assert (await Bot(pg_pool, bus).status())["paper"]["today"] == 0  # not the bot's trades
    # managed by the bot on 1m candles: +2.5R, then the trailed stop
    t0 = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=30)
    await pg_pool.execute("UPDATE bot_trades SET filled_at = $1, opened_at = $1", t0)
    for i, p in enumerate((50_800, 52_000, 51_000), 1):
        await pg_pool.execute(
            "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
            " source) VALUES ('BTCUSD', '1m', false, $1, $2, $2, $2, $2, 1, 'delta')",
            t0 + timedelta(minutes=i), D(p),
        )  # fmt: skip
    await a.bot.manage()
    r = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'confluence_wide'")
    assert r["result"] == "trail" and 1.3 < float(r["r_mult"]) < 1.5
    await pg_pool.execute("UPDATE strategies SET paused = true WHERE name = 'confluence_wide'")
    await a._paper_wide("BTCUSD", IDEA | {"time": 3})
    assert await pg_pool.fetchval("SELECT count(*) FROM bot_trades") == 2
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 0
