"""The ideas nobody took, replayed on candles and added up (engine/analysis/ideareplay.py)."""

from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import ideareplay as ir
from engine.common import jsonx
from engine.jarvis import tools as T
from engine.tests.integration.test_market_journal import candles

NOW = datetime.now(UTC).replace(second=0, microsecond=0)


async def idea(pool, t, at, side="buy", kind="signal.retest", stop=49_800, target=50_400, **more):
    p = {"id": f"BTCUSD:7:{t}", "symbol": "BTCUSD", "side": side, "entry": 50_000, "trend": "up"}
    if stop:
        p |= {"stop": stop, "target_2r": target}
    return await pool.fetchval(
        "INSERT INTO alert_log (ts, severity, kind, title, channels, payload)"
        " VALUES ($1, 'info', $2, 'x', '{}', $3::jsonb) RETURNING id",
        at, kind, jsonx.dumps(p | more).decode(),
    )  # fmt: skip


async def test_ideas_are_replayed_after_fees_and_added_up(pg_pool, bus):
    start = NOW - timedelta(hours=5)
    # 5 a minute up from 50,000 for 3 hours (each bar spans +-20), then no candles
    await candles(pg_pool, start, 180, px=50_000, step=5)
    win = await idea(pg_pool, 1, start)
    lose = await idea(pg_pool, 2, start + timedelta(minutes=1), "sell", stop=50_200, target=49_600)
    run = await idea(pg_pool, 3, start + timedelta(minutes=2), stop=49_000, target=52_000)
    await idea(pg_pool, 4, start, stop=None, merged="the same call went out within the hour")
    wide = await idea(pg_pool, 5, start, kind="signal.confluence")
    await pg_pool.execute(  # Confluence with room took this one
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id) VALUES ('paper', 'confluence_wide', 'BTCUSD', 'buy', 1,"
        " 50000, 49200, 60000, 5, 'confluence_wide:BTCUSD:5')"
    )
    assert await ir.resolve(pg_pool, NOW) == 4  # the merged one has no levels
    res = {r["alert_id"]: r for r in await pg_pool.fetch("SELECT * FROM idea_results")}
    w = res[win]
    # +400 x 1 BTC (1,000 lots) less 0.05 % in and 0.02 % out
    assert w["outcome"] == "target" and float(w["pnl_usd"]) == 400 - 25 - 10.08
    assert w["r"] == round((400 - 35.08) / 200, 3) and w["best_r"] >= 2
    x = res[lose]
    assert x["outcome"] == "stop" and x["r"] < -1  # the stop and the fees
    assert res[run]["outcome"] == "open" and res[run]["r"] > 0 and wide in res
    b = await ir.board(pg_pool, 14)
    assert (b["total"]["ideas"], b["total"]["closed"], b["total"]["open"]) == (3, 2, 1)
    assert b["total"]["target"] == b["total"]["stop"] == 1 and b["total"]["verdict"] == "early"
    keys = {g["key"]: g for g in b["groups"]}
    assert set(keys) == {"missed_retest", "with_trend", "against_trend"}  # the taken one is out
    assert keys["against_trend"]["stop"] == 1 and keys["with_trend"]["target"] == 1
    assert b["one_at_a_time"]["trades"] == 1  # the others came while it was on
    taken = next(i for i in await ir.ideas(pg_pool, 14) if i["type"] == "confluence")
    assert taken["paper"]["strategy"] == "confluence_wide"
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "missed_ideas", {})
    assert ok and "Retest: 2 finished of 3" in said and "too early" in said
    # with room: the stop 800 away, 920 ahead at the best, so it trails at 50,120 and still runs
    assert w["room_outcome"] == "open" and w["room_r"] > 0.9
    assert float(w["room_usd"]) == pytest.approx(w["room_r"] * 200, abs=0.2)  # same dollars at risk
    m = b["total"]["room"]
    assert (m["ideas"], m["running"]) == (3, 2) and x["room_outcome"] == "stop"
    assert "with room" in said and "The same 3 ideas" in said
    # two days later the running one is closed at the last price, with room they go on for 30 days
    assert await ir.resolve(pg_pool, NOW + timedelta(hours=60)) == 3
    assert await pg_pool.fetchval(
        "SELECT outcome FROM idea_results WHERE alert_id = $1", run) == "time"  # fmt: skip
    assert await ir.resolve(pg_pool, NOW + timedelta(hours=60)) == 0
    assert await ir.resolve(pg_pool, NOW + timedelta(days=31)) == 3
    assert await ir.resolve(pg_pool, NOW + timedelta(days=32)) == 0


def test_with_room_a_turn_back_that_stops_the_idea_can_still_win():
    def bar(hi, lo):
        return {"ts": NOW, "high": hi, "low": lo, "close": (hi + lo) / 2}

    # +1.4R, back through the 5-point stop, then up 40: out 20 behind the best price
    bars = [bar(107, 100), bar(101, 94), bar(140, 101), bar(139, 119)]
    tight = ir.walk("buy", 100, 95, 110, bars, False)
    assert tight["outcome"] == "stop" and tight["best"] == 7
    assert ir.walk_room("buy", 100, 95, bars, False) == {
        "outcome": "trail", "price": 120, "stop": 80}  # fmt: skip
    assert ir.walk_room("buy", 100, 95, [bar(101, 79)], False)["outcome"] == "stop"
    assert ir.walk_room("sell", 100, 105, [bar(99, 60), bar(81, 70)], False)["price"] == 80
    assert ir.walk_room("buy", 100, 95, [], True)["outcome"] == "no_data"


async def test_old_ideas_are_not_kept_out_by_running_ones(pg_pool):
    await candles(pg_pool, NOW - timedelta(hours=5), 180, px=50_000, step=0)
    for i in range(3):
        await idea(pg_pool, i, NOW - timedelta(hours=4, minutes=i))
    for _ in range(3):
        await ir.resolve(pg_pool, NOW, limit=1)
    assert await pg_pool.fetchval("SELECT count(*) FROM idea_results") == 3


def test_a_minute_with_both_levels_is_a_stop_and_bad_levels_are_left_out():
    bar = {"ts": NOW, "high": 111, "low": 94, "close": 100}
    assert ir.walk("buy", 100, 95, 110, [bar], False)["outcome"] == "stop"
    assert ir.walk("buy", 100, 101, 110, [bar], False) is None
    assert ir.walk("buy", 100, 95, 110, [], True)["outcome"] == "no_data"


async def test_the_replay_and_the_paper_book_show_one_size(pg_pool):
    for i, sym in enumerate(("BTCUSD", "XAUTUSD", "ETHUSD")):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id) VALUES ('paper','x',$1,'buy',3,100,90,120,1,$2)",
            sym, f"s{i}",
        )  # fmt: skip
    rows = await pg_pool.fetch(
        "SELECT t.size, shown_lots(t.symbol, p.contract_value) AS lots FROM bot_trades_shown t"
        " LEFT JOIN products p ON p.symbol = t.symbol"
    )
    assert len(rows) == 3 and all(r["size"] == r["lots"] for r in rows)
