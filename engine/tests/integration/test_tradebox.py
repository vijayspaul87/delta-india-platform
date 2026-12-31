"""The trade box: the newest STRONG or PROBABLE still running, and when it goes away."""

import json
from datetime import timedelta

from engine.analysis import tradebox, verdict
from engine.jarvis import tools as T
from engine.tests.integration.test_market_journal import NOW, candles
from engine.tests.integration.test_verdict_grade import v


async def call(pool, aid, at, *, source="signal.confluence", word="BUY", strong=True, side="buy",
               entry=50_000, stop=49_800, target=50_400, exits=None):  # fmt: skip
    await verdict.save(pool, source, aid, "BTCUSD", v(word, side), entry, stop, target, exits=exits)
    await pool.execute("UPDATE market_calls SET created_at = $2 WHERE alert_id = $1", aid, at)
    await pool.execute(
        "INSERT INTO alert_log (ts, severity, kind, title, channels, payload)"
        " VALUES ($1, 'important', $2, 't', '{}', $3::jsonb)",
        at, source, json.dumps({"id": aid, "strong": strong}),
    )  # fmt: skip


async def test_probable_until_its_target(pg_pool, bus):
    # up 5 a minute: the target 400 above is touched after about 80 minutes
    await candles(pg_pool, NOW, 180, px=50_000, step=5)
    assert await tradebox.box(pg_pool, "BTCUSD", NOW) is None
    await call(pg_pool, "weak", NOW, strong=False)
    await call(pg_pool, "wait", NOW, word="WAIT")
    soon, later = NOW + timedelta(minutes=30), NOW + timedelta(minutes=120)
    assert await tradebox.box(pg_pool, "BTCUSD", soon) is None
    await call(pg_pool, "good", NOW)
    b = await tradebox.box(pg_pool, "BTCUSD", soon)
    assert b and (b["kind"], b["side"], b["entry"], b["stop"], b["target"]) == (
        "probable", "buy", 50_000, 49_800, 50_400)  # fmt: skip
    assert "loses 200.0 points" in (t := tradebox.text("BTCUSD", b))
    assert "makes 400.0 points" in t and "PROBABLE BUY" in t
    assert await tradebox.box(pg_pool, "XAUTUSD", soon) is None
    assert await tradebox.box(pg_pool, "BTCUSD", later) is None  # the target was touched
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "trade_box", {"symbol": "BTCUSD"})
    assert ok and "no box" in text


async def test_the_newest_running_one_wins(pg_pool):
    await candles(pg_pool, NOW, 60, px=50_000, step=0)
    ex = {"stop0": "49700", "atr": "200", "mult": 5, "after_r": 1, "be_r": 0}
    await call(pg_pool, "s", NOW, source="signal.strong", stop=49_700, target=500_000, exits=ex)
    at = NOW + timedelta(minutes=30)
    b = await tradebox.box(pg_pool, "BTCUSD", at)
    assert b and (b["kind"], b["target"], b["trail_from"]) == ("strong", None, 50_700)
    assert "no target, the stop follows the price from 50,700.0" in tradebox.text("BTCUSD", b)
    await call(pg_pool, "p", NOW + timedelta(minutes=10))
    b = await tradebox.box(pg_pool, "BTCUSD", at)
    assert b and b["kind"] == "probable"
    # over by its result: the older STRONG is still running, so its box comes back
    await pg_pool.execute("UPDATE market_calls SET outcome = 'stop' WHERE alert_id = 'p'")
    b = await tradebox.box(pg_pool, "BTCUSD", at)
    assert b and b["kind"] == "strong"
    moved = tradebox.text("BTCUSD", b | {"stop": 50_300.0})
    assert "keeps 300.0 points" in moved
