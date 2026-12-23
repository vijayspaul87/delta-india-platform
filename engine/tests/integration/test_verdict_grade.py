"""The alerts' calls graded on a real database: a BUY whose 2R target came first, a WAIT whose
idea hit the stop (waiting was right), one still running, one whose window ended flat; then the
scorecard and Jarvis's call_scorecard tool."""

from datetime import UTC, datetime, timedelta

from engine.analysis import verdict
from engine.jarvis import tools as T
from engine.tests.integration.test_market_journal import candles

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


def v(call: str, side: str = "buy") -> dict:
    return {"call": call, "idea_side": side, "agree": 4 if call != "WAIT" else 1, "against": 0,
            "frames_n": 4, "confidence": "high" if call != "WAIT" else "low",
            "why": "" if call != "WAIT" else "the 4h trend is against it"}  # fmt: skip


async def test_calls_graded_and_scored(pg_pool, bus):
    pool = pg_pool
    # price climbs 5 a minute from 50,000 for 3 hours (each 1m bar spans +-20)
    await candles(pool, NOW, 180, px=50_000, step=5)
    await verdict.save(pool, "signal.ob", "a", "BTCUSD", v("BUY"), 50_000, 49_800, 50_400)
    await verdict.save(pool, "signal.ob", "b", "BTCUSD", v("WAIT", "sell"), 50_000, 50_300, 49_400)
    await verdict.save(pool, "signal.ob", "c", "BTCUSD", v("BUY"), 50_000, 40_000, 90_000)
    await verdict.save(pool, "signal.ob", "a", "BTCUSD", v("SELL"), 1, 1, 1)  # once per alert
    await pool.execute("UPDATE market_calls SET created_at = $1", NOW)
    # an hour in: the BUY reached 2R, the WAIT's SELL idea hit its stop; "c" still running
    assert len(await verdict.grade(pool, NOW + timedelta(hours=1, minutes=30))) == 2
    rows = {r["alert_id"]: r for r in await pool.fetch("SELECT * FROM market_calls")}
    assert {k: r["outcome"] for k, r in rows.items()} == {"a": "target", "b": "stop", "c": None}
    # each rated with the reason in words
    ok, title, why = verdict.result(rows["a"])
    assert ok == "passed" and title == "✅ PASSED · BUY BTCUSD at 50,000.0 (16 Dec 10:00 UTC)"
    assert why.startswith("the 2R target 50,400.0 was reached at 16 Dec ")
    ok, title, why = verdict.result(rows["b"])
    assert ok == "passed" and title.startswith("✅ WAIT was right · SELL idea BTCUSD")
    assert "the stop 50,300.0 was hit" in why and "Waiting saved a loss." in why
    # its window over: neither level, graded "time" with the move in its favour
    [late] = await verdict.grade(pool, NOW + timedelta(hours=49))
    assert verdict.result(late)[0] == "no_result"
    assert late["note"].startswith("neither the stop nor 2R within 48 h; ended +")
    c = await pool.fetchrow("SELECT outcome, move_pct FROM market_calls WHERE alert_id = 'c'")
    assert c["outcome"] == "time" and c["move_pct"] > 0
    await pool.execute("UPDATE market_calls SET created_at = now()")  # inside the 60 days
    rows = await verdict.scorecard(pool)
    follow = next(r for r in rows if r["kind"] == "follow")
    assert (follow["graded"], follow["target"], follow["stop"]) == (2, 1, 0)
    wait = next(r for r in rows if r["kind"] == "wait")
    assert (wait["graded"], wait["stop"]) == (1, 1)
    _, said, ok = await T.run_tool(T.Ctx(pool, bus, 0), "call_scorecard", {"symbol": "BTCUSD"})
    assert ok and "signal.ob FOLLOW: 2 graded, 50% reached 2R" in said
    assert "signal.ob WAIT: 1 graded" in said and "-> stop: the stop 50,300.0 was hit" in said
    assert "Alerts watch (each the same way): BTCUSD" in said
