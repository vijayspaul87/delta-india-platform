"""Candles from the database for strategies (live runner, backtests)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import asyncpg

from engine.strategies.ta import Bar

CHUNK = timedelta(days=30)


async def load_1m(pool: asyncpg.Pool, symbol: str, since: datetime, *, mark: bool) -> list[Bar]:
    """1m bars from `since` (oldest first), read a month at a time as floats: years of
    history (Bybit, for backtests) would otherwise sit in memory as Decimal rows. The last
    read is open-ended (no upper time bound)."""
    q = (
        "SELECT extract(epoch FROM ts)::bigint AS t, open::float8 AS o, high::float8 AS h,"
        " low::float8 AS l, close::float8 AS c, coalesce(volume, 0)::float8 AS v"
        " FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark = $2 AND ts >= $3"
    )
    out: list[Bar] = []
    t = since
    while True:
        nxt = t + CHUNK
        last = nxt >= datetime.now(UTC)
        if last:
            rows = await pool.fetch(q + " ORDER BY ts", symbol, mark, t)
        else:
            rows = await pool.fetch(q + " AND ts < $4 ORDER BY ts", symbol, mark, t, nxt)
        out += [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows]
        if last:
            return out
        t = nxt
