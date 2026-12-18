"""Bybit history: days from a (fake) archive are stored as BYBIT:<symbol> 1m candles, apart from
Delta's own; a second run loads only what is missing; forget deletes only the Bybit rows."""

import gzip
from datetime import UTC, date, datetime, timedelta

import httpx

from engine.scripts import bybit_history as bh


def day_file(day: date) -> bytes:
    t0 = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    lines = ["timestamp,symbol,side,size,price,tickDirection,trdMatchID"]
    for m in range(3):  # three minutes, two trades each, newest-first like older files
        for k, px in ((40, 101 + m), (10, 100 + m)):
            lines.append(f"{t0 + 60 * m + k}.5,BTCUSDT,Buy,0.5,{px},PlusTick,x")
    return gzip.compress("\n".join(lines).encode())


async def test_load_resume_and_forget(pg_pool):
    today = datetime.now(UTC).date()
    days = [today - timedelta(days=i) for i in (5, 4, 3, 1)]
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        calls.append(path)
        if path.endswith("/"):
            links = "".join(f'<a href="BTCUSDT{d}.csv.gz">x</a>' for d in days)
            return httpx.Response(200, text=links)
        d = date.fromisoformat(path.rsplit("BTCUSDT", 1)[1][:10])
        return httpx.Response(200, content=day_file(d))

    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD', '1m', false, now(), 1, 1, 1, 1, 'rest')"
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert await bh.load_symbol(pg_pool, c, "BTCUSD", None, today) == 0
        rows = await pg_pool.fetch(
            "SELECT ts, open, high, low, close, volume, source FROM candles"
            " WHERE symbol = 'BYBIT:BTCUSD' ORDER BY ts"
        )
        assert len(rows) == 12 and {r["source"] for r in rows} == {"bybit"}
        first = rows[0]
        assert (float(first["open"]), float(first["close"])) == (100, 101)  # by time, not file
        assert float(first["volume"]) == 1000  # 1 BTC in 0.001 contracts
        assert rows[0]["ts"].date() == days[0]

        calls.clear()  # second run: only the last two finished days are fetched again
        assert await bh.load_symbol(pg_pool, c, "BTCUSD", None, today) == 0
        fetched = sorted(p.rsplit("BTCUSDT", 1)[1][:10] for p in calls if p.endswith(".gz"))
        assert fetched == [str(today - timedelta(days=1))]  # the day before it is not listed

    n = await pg_pool.fetchval("SELECT count(*) FROM candles WHERE symbol = 'BYBIT:BTCUSD'")
    assert n == 12
    await bh.forget(pg_pool, ["BTCUSD"])
    assert await pg_pool.fetchval("SELECT count(*) FROM candles WHERE symbol LIKE 'BYBIT:%'") == 0
    assert await pg_pool.fetchval("SELECT count(*) FROM candles WHERE symbol = 'BTCUSD'") == 1
