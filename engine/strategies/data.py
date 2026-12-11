"""Candles from the database for strategies (live runner, backtests)."""

from __future__ import annotations

from datetime import datetime

import asyncpg

from engine.strategies.ta import Bar


async def load_1m(pool: asyncpg.Pool, symbol: str, since: datetime, *, mark: bool) -> list[Bar]:
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND is_mark = $2 AND ts >= $3 ORDER BY ts",
        symbol,
        mark,
        since,
    )
    return [
        Bar(int(r["ts"].timestamp()), float(r["open"]), float(r["high"]), float(r["low"]),
            float(r["close"]), float(r["volume"] or 0))
        for r in rows
    ]  # fmt: skip
