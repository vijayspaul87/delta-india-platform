"""The MACD as words (engine/analysis/macd.py)."""

import math
import time

from engine.analysis import macd as M
from engine.jarvis import brain
from engine.jarvis import tools as T
from engine.strategies.ta import Bar


def test_read_finds_the_side_and_the_last_cross():
    close = [100 + 10 * math.sin(i / 12) for i in range(160)]
    bars = [Bar(i * 60, c, c, c, c) for i, c in enumerate(close)]
    r = M.read(bars)
    m, s = M.lines(close)
    assert r is not None and r["macd"] == m[-1] and abs(s[-1] - sum(m[-9:]) / 9) < 1e-9
    k = len(close) - 1 - r["cross_ago"]
    side = [a >= b for a, b in zip(m, s, strict=True)]
    assert side[k] == r["up"] and side[k - 1] != r["up"] and set(side[k:]) == {r["up"]}
    assert r["cross_at"] == bars[k].time
    assert M.read(bars[:20]) is None


async def test_jarvis_reads_the_macd_for_free(pg_pool, bus):
    now = int(time.time()) // 3600 * 3600
    for i in range(200):
        px = 50000 + 20 * i + 300 * math.sin(i / 9)
        await pg_pool.execute(
            "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
            " source) VALUES ('BTCUSD', '1h', false, to_timestamp($1), $2::float8, $2::float8,"
            " $2::float8, $2::float8, 1, 'rest')",
            now - (200 - i) * 3600, px,
        )  # fmt: skip
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "macd", {"symbol": "BTCUSD", "resolution": "1h"})
    assert ok and "1h: MACD" in text and "last cross" in text and "lost after fees" in text
    hit = await brain.match(pg_pool, "what does the macd say on bitcoin?")
    assert hit is not None and hit.calls[0]["tool"] == "macd"
    assert "1h: MACD" in await brain.answer(c, hit)
