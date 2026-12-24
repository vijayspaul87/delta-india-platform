"""Candles from the database for strategies (live runner, backtests)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta

import asyncpg

from engine.strategies.ta import Bar, resample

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


async def load_resampled(
    pool: asyncpg.Pool, symbol: str, since: datetime, until: datetime, minutes: Sequence[int]
) -> tuple[int | None, dict[int, list[Bar]]]:
    """(time of the first 1m bar, {minutes: bars}) between two times, traded prices. Merged a
    month at a time, so years of history never sit in memory as 1m bars."""
    first: int | None = None
    out: dict[int, list[Bar]] = {m: [] for m in minutes}
    async for part in _months(pool, symbol, since, until):
        first = part[0].time if first is None else first
        for m in out:
            out[m] += resample(part, m)
    return first, out


async def _months(
    pool: asyncpg.Pool, symbol: str, since: datetime, until: datetime
) -> AsyncIterator[list[Bar]]:
    # whole UTC days: every timeframe used divides a day, so no bar is cut in two
    t = since.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    while t < until:
        nxt = min(t + CHUNK, until)
        rows = await pool.fetch(
            "SELECT extract(epoch FROM ts)::bigint AS t, open::float8 AS o, high::float8 AS h,"
            " low::float8 AS l, close::float8 AS c, coalesce(volume, 0)::float8 AS v FROM candles"
            " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark AND ts >= $2 AND ts < $3"
            " ORDER BY ts",
            symbol, t, nxt,
        )  # fmt: skip
        if rows:
            yield [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows]
        t = nxt
