"""The alerts learn from their results: counting, doubting per symbol, lessons from the nightly
research tested on later calls, the guard the alerts ask, the migration's backfill."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from engine.analysis import alertlearn as L
from engine.analysis import verdict
from engine.common.trading.streams import ALERTS
from engine.jarvis import changes
from engine.jarvis import tools as T

NOW = datetime.now(UTC)
IDEA = {"title": "Skip night buys", "why": "thin market", "data": "calls", "mode": "skip",
        "side": "buy", "hours_utc": [2], "test": {"verdict": "holds"}}  # fmt: skip


async def call(pool, key, r, at, *, kind="signal.frvp", sym="BTCUSD", side="buy", word=None,
               hold=30):  # fmt: skip
    await pool.execute(
        "INSERT INTO market_calls (created_at, graded_at, source, alert_id, symbol, call,"
        " idea_side, entry, stop, target, agree, against, frames, confidence, outcome, r)"
        " VALUES ($1, $2, $3, $4, $5, $6, $7, 100, 99, 102, 3, 1, 4, 'high', $8, $9)",
        at, at + timedelta(minutes=hold), kind, key, sym, word or side.upper(), side,
        "target" if r > 0 else "stop", r,
    )  # fmt: skip


async def test_counts_and_doubts_one_symbol_only(pg_pool, bus):
    pool = pg_pool
    for i in range(25):
        at = NOW - timedelta(days=30 - i)
        await call(pool, f"b{i}", 1.8 if i % 5 == 0 else -1.2, at)
        await call(pool, f"g{i}", -1.2 if i % 5 == 0 else 1.8, at, sym="XAUTUSD")
    await call(pool, "w1", 1.8, NOW - timedelta(days=2), word="WAIT")
    await call(pool, "w2", -1.2, NOW - timedelta(days=2), word="WAIT")
    b, g = await L.table(pool)
    assert (b["right"], b["failed"], b["missed"], b["saved"]) == (5, 20, 1, 1)
    assert (b["verdict"], g["verdict"]) == ("losing", "earning")
    out = await L.maybe_run(pool, bus, NOW.replace(hour=21))
    assert out and out["acts"] == 1
    assert await L.maybe_run(pool, bus, NOW.replace(hour=22)) is None  # once a day
    assert await L.maybe_run(pool, bus, NOW.replace(hour=5) + timedelta(days=1)) is None
    guard = await L.guard(pool)
    assert "lost -0.60R a trade" in guard.why("signal.frvp", "BTCUSD", "buy")
    assert guard.why("signal.frvp", "XAUTUSD", "buy") == ""
    [said] = [d["title"] for _, k, d in await bus.read(ALERTS) if k == "jarvis.act"]
    assert said == "Learned: signal.frvp:BTCUSD alerts now say WAIT"
    _, said, ok = await T.run_tool(T.Ctx(pool, bus, None), "alert_learning", {})
    assert ok and "signal.frvp BTCUSD: 5 right, 20 failed, 1 missed, 1 losses avoided" in said
    assert "doubted, says WAIT" in said and "earning, not proven" in said


async def test_ten_alerts_on_one_move_are_one_trade(pg_pool):
    for i in range(30):  # all inside the first one's life
        await call(pg_pool, f"x{i}", -1.2, NOW - timedelta(days=3, minutes=-i), hold=600)
    [g] = await L.table(pg_pool)
    assert (g["failed"], g["trades"], g["verdict"]) == (30, 1, "early")


async def test_a_lesson_must_hold_on_later_calls(pg_pool, bus):
    pool = pg_pool
    found = NOW - timedelta(days=30)
    weak = {**IDEA, "title": "weak", "test": {"verdict": "weak"}}
    sure = {**IDEA, "title": "by confidence", "confidence": ["high"]}
    assert await L.remember(pool, [IDEA, weak, sure], found) == 1
    assert await L.remember(pool, [IDEA], found) == 0  # the same rule once
    for i in range(20):
        day = (NOW - timedelta(days=29 - i)).replace(hour=2, minute=0)
        await call(pool, f"n{i}", 1.8 if i % 6 == 0 else -1.2, day)
        for h in (9, 15):
            await call(pool, f"d{i}{h}", 1.8 if i % 2 else -1.2, day.replace(hour=h))
    assert (await L.guard(pool)).lessons == []  # held on the past only: not used yet
    await L.run(pool, bus, NOW)
    [x] = await L.lessons(pool)
    assert x["status"] == "on" and "later trades" in x["note"]
    guard = await L.guard(pool)
    night, noon = NOW.replace(hour=2), NOW.replace(hour=12)
    v = {"agree": 3, "against": 1, "confidence": "high", "call": "BUY"}
    why = guard.why("signal.ob", "BTCUSD", "buy", v, night)
    assert why.startswith("learned: Skip night buys")
    assert guard.why("signal.ob", "BTCUSD", "buy", v, noon) == ""
    assert guard.why("signal.ob", "BTCUSD", "sell", v, night) == ""
    held = verdict.hold(v, why)
    assert (held["call"], held["confidence"], held["why"]) == ("WAIT", "low", why)
    # undo on the Jarvis screen: off, and not tried again
    cid = await pool.fetchval("SELECT id FROM jarvis_changes WHERE tool = 'alert_lesson'")
    ok, _ = await changes.undo(pool, cid, "owner")
    assert ok and (await L.lessons(pool))[0]["status"] == "off"
    assert await L.remember(pool, [IDEA], NOW) == 0


SQL = Path("engine/db/migrations/0083_alert_learning.sql").read_text()


async def test_old_results_get_their_r(pg_pool):
    pool = pg_pool
    for k, o, move in (("t", "target", None), ("s", "stop", None), ("e", "time", 0.5)):
        await call(pool, k, 1.0, NOW)
        await pool.execute(
            "UPDATE market_calls SET outcome = $2, move_pct = $3, r = NULL WHERE alert_id = $1",
            k, o, move,
        )  # fmt: skip
    await pool.execute(SQL)  # safe to run again
    r = {x["alert_id"]: x["r"] for x in await pool.fetch("SELECT alert_id, r FROM market_calls")}
    # risk 1 point; fees with GST: 0.059 in, 0.024 out at a target, 0.058 at the stop
    assert r == {"t": 1.917, "s": -1.117, "e": 0.382}
    assert r["t"] == verdict.after_fees("buy", 100, 99, 102, 0.0005, 0.0002)


def test_judging_a_lesson():
    def rows(rs, side="buy"):
        return [{"source": "signal.ob", "symbol": "BTCUSD", "idea_side": side, "call": "BUY",
                 "agree": 3, "against": 0, "confidence": "high", "r": r,
                 "created_at": NOW + timedelta(hours=i), "graded_at": NOW + timedelta(hours=i)}
                for i, r in enumerate(rs)]  # fmt: skip

    rule = {"mode": "skip", "side": "buy"}
    others = rows([0.5] * 60, "sell")
    assert L.judge_lesson(rule, rows([-1.0] * 5) + others, 10)[0] == "testing"
    assert L.judge_lesson(rule, rows([-1.0] * 5) + others, 61)[0] == "dropped"
    assert L.judge_lesson(rule, rows([-1.0, -1.0, 1.8] * 6) + others, 10)[0] == "testing"
    assert L.judge_lesson(rule, rows([-1.0, -1.0, -1.0, 1.8] * 8) + others, 10)[0] == "on"
    assert L.judge_lesson(rule, rows([1.8, -1.0] * 21) + others, 10)[0] == "dropped"
    assert L.judge_lesson(rule, rows([-1.0] * 30), 10)[0] == "dropped"  # it would stop them all
