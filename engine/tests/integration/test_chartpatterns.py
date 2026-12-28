"""Jarvis reads the chart's reversal patterns, from the coarsest stored candles that have them."""

from datetime import UTC, datetime

from engine.analysis import chartpatterns as P
from engine.jarvis import brain
from engine.jarvis import tools as T
from engine.tests.unit.test_chartpatterns import TOPS, path


async def test_jarvis_reads_the_patterns(pg_pool, bus):
    P._CACHE.clear()
    b = path(TOPS["double_top"])
    now = int(datetime.now(UTC).timestamp()) // 3600 * 3600
    # the last one here is still open: never part of a pattern
    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ('BTCUSD', '1h', false, to_timestamp($1), $2::float8, $3::float8,"
        " $4::float8, $5::float8, 1, 'ws')",
        [(now - 3600 * (len(b) - 1 - i), x.open, x.high, x.low, x.close) for i, x in enumerate(b)],
    )
    got = await P.candles(pg_pool, "BTCUSD", 60)
    assert len(got) == len(b) - 1 and got[-1].time == now - 3600
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "chart_patterns", {"symbol": "BTCUSD", "resolution": "1h"})
    assert ok and "Double top (M) (down)" in text and "still running" in text
    assert "no better than random" in text
    # a free answer, with and without a symbol
    for q in ("any double top on bitcoin?", "any head and shoulders on the chart?"):
        hit = await brain.match(pg_pool, q)
        assert hit is not None and hit.calls[0]["tool"] == "chart_patterns", q
        assert "1h" in await brain.answer(c, hit)
    # kept until the next candle closes
    await pg_pool.execute("DELETE FROM candles")
    assert (await P.board(pg_pool, "BTCUSD", 60))["patterns"]
