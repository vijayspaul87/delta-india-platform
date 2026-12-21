"""Persist market data to Postgres/TimescaleDB.

High-rate data (trades, mark prices) is buffered and written in batches; everything else is
written immediately. All inserts are idempotent, so replays after a reconnect are harmless.

Candles: REST (/v2/history/candles) is the authoritative source. A WS candle never overwrites
a REST candle; a REST candle always overwrites a WS one.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common import jsonx
from engine.common.marketdata.events import (
    BookSnapshot,
    Candle,
    FundingRate,
    MarkPrice,
    Trade,
)
from engine.common.products import Product

log = logging.getLogger(__name__)


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def us_to_dt(us: int) -> datetime:
    return _EPOCH + timedelta(microseconds=us)  # exact; no float rounding


def s_to_dt(s: int) -> datetime:
    return datetime.fromtimestamp(s, tz=UTC)


def dt_to_s(dt: datetime) -> int:
    return int(dt.timestamp())


_UPSERT_CANDLE = """
INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,
                     source, closed, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, now())
ON CONFLICT (symbol, resolution, is_mark, ts) DO UPDATE SET
    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low, close = EXCLUDED.close,
    volume = EXCLUDED.volume, source = EXCLUDED.source, closed = EXCLUDED.closed,
    updated_at = now()
WHERE candles.source <> 'rest' OR EXCLUDED.source = 'rest'
"""

_LAST_ANY_CANDLE = (
    "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = $2 AND is_mark = $3"
)
_LAST_CLOSED_CANDLE = _LAST_ANY_CANDLE + " AND closed"


class MarketDataStore:
    def __init__(
        self, pool: asyncpg.Pool, *, max_batch: int = 2000, flush_interval_s: float = 1.0
    ) -> None:
        self.pool = pool
        self.max_batch = max_batch
        self.flush_interval_s = flush_interval_s
        self._trades: list[tuple[Any, ...]] = []
        self._marks: list[tuple[Any, ...]] = []
        self._lock = asyncio.Lock()
        self.rows_written = 0

    # ------------------------------------------------------- buffered writes

    def add_trade(self, t: Trade) -> None:
        self._trades.append((us_to_dt(t.ts_us), t.symbol, t.price, t.size, t.buyer_role))

    def add_mark(self, m: MarkPrice) -> None:
        self._marks.append((us_to_dt(m.ts_us), m.symbol, m.price))

    @property
    def pending(self) -> int:
        return len(self._trades) + len(self._marks)

    async def flush(self) -> None:
        async with self._lock:
            trades, self._trades = self._trades, []
            marks, self._marks = self._marks, []
            if not trades and not marks:
                return
            try:
                async with self.pool.acquire() as conn, conn.transaction():
                    if trades:
                        await conn.executemany(
                            "INSERT INTO ticks (ts, symbol, price, size, buyer_role) "
                            "VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING",
                            trades,
                        )
                    if marks:
                        await conn.executemany(
                            "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1, $2, $3) "
                            "ON CONFLICT DO NOTHING",
                            marks,
                        )
            except Exception:
                # Put rows back so a transient DB error doesn't lose data; cap memory.
                self._trades = (trades + self._trades)[-self.max_batch * 50 :]
                self._marks = (marks + self._marks)[-self.max_batch * 50 :]
                raise
            self.rows_written += len(trades) + len(marks)

    async def run_flusher(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.flush_interval_s)
            except TimeoutError:
                pass
            try:
                await self.flush()
            except Exception:
                log.exception("market data flush failed; will retry")

    # ------------------------------------------------------- direct writes

    async def upsert_candles(self, candles: list[Candle], source: str) -> None:
        if not candles:
            return
        rows = [
            (
                c.symbol, c.resolution, c.is_mark, s_to_dt(c.start_s), c.open, c.high, c.low,
                c.close, c.volume, source, c.closed or source == "rest",
            )
            for c in candles
        ]  # fmt: skip
        async with self.pool.acquire() as conn:
            await conn.executemany(_UPSERT_CANDLE, rows)

    async def add_book_snapshot(self, s: BookSnapshot) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks) "
                "VALUES ($1, $2, $3, $4::jsonb, $5::jsonb) ON CONFLICT DO NOTHING",
                us_to_dt(s.ts_us), s.symbol, s.seq,
                jsonx.dumps(s.bids).decode(), jsonx.dumps(s.asks).decode(),
            )  # fmt: skip

    async def add_walls(self, symbol: str, ts: datetime, walls: list[dict[str, Any]]) -> None:
        """Order book walls found in the full local book (engine/analysis/bigflow.py)."""
        if not walls:
            return
        async with self.pool.acquire() as conn:
            await conn.executemany(
                "INSERT INTO book_walls (ts, symbol, side, price, bucket, size, mult) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7)",
                [
                    (ts, symbol, w["side"], Decimal(str(w["price"])),
                     Decimal(str(w["bucket"])), Decimal(str(w["size"])), w["mult"])
                    for w in walls
                ],
            )  # fmt: skip

    async def add_funding(self, f: FundingRate) -> None:
        nxt = us_to_dt(f.next_funding_us) if f.next_funding_us else None
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO funding_rates (ts, symbol, rate, interval_s, next_funding_at) "
                "VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING",
                us_to_dt(f.ts_us), f.symbol, f.rate, f.interval_s, nxt,
            )  # fmt: skip

    async def add_system_event(self, kind: str, payload: dict[str, Any]) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO system_events (kind, payload) VALUES ($1, $2::jsonb)",
                kind,
                jsonx.dumps(payload, default=str).decode(),
            )

    async def upsert_products(self, products: list[Product]) -> None:
        rows = [
            (
                p.id, p.symbol, p.contract_type, p.state, getattr(p, "trading_status", None),
                p.tick_size, p.contract_value, jsonx.dumps(p.model_dump(), default=str).decode(),
            )
            for p in products
        ]  # fmt: skip
        async with self.pool.acquire() as conn:
            await conn.executemany(
                """INSERT INTO products (id, symbol, contract_type, state, trading_status,
                                         tick_size, contract_value, raw, updated_at)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, now())
                   ON CONFLICT (id) DO UPDATE SET symbol = EXCLUDED.symbol,
                     contract_type = EXCLUDED.contract_type, state = EXCLUDED.state,
                     trading_status = EXCLUDED.trading_status, tick_size = EXCLUDED.tick_size,
                     contract_value = EXCLUDED.contract_value, raw = EXCLUDED.raw,
                     updated_at = now()""",
                rows,
            )

    # ------------------------------------------------------------- gaps

    async def open_gap(
        self, feed: str, start: datetime, reason: str, symbol: str | None = None
    ) -> int:
        async with self.pool.acquire() as conn:
            gap_id: int = await conn.fetchval(
                "INSERT INTO data_gaps (feed, symbol, gap_start, reason) "
                "VALUES ($1, $2, $3, $4) RETURNING id",
                feed, symbol, start, reason,
            )  # fmt: skip
        return gap_id

    async def close_gap(self, gap_id: int, end: datetime, backfilled: bool = False) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data_gaps SET gap_end = $2, backfilled = $3 WHERE id = $1",
                gap_id, end, backfilled,
            )  # fmt: skip

    async def close_open_gaps(self, feed: str, end: datetime) -> int:
        """At startup: gaps left open by a crash end now."""
        async with self.pool.acquire() as conn:
            res: str = await conn.execute(
                "UPDATE data_gaps SET gap_end = $2 WHERE feed = $1 AND gap_end IS NULL", feed, end
            )
        return int(res.split()[-1])

    # ------------------------------------------------------------- reads

    async def last_candle_start(
        self, symbol: str, resolution: str, *, is_mark: bool = False, closed_only: bool = True
    ) -> int | None:
        q = _LAST_CLOSED_CANDLE if closed_only else _LAST_ANY_CANDLE
        async with self.pool.acquire() as conn:
            ts: datetime | None = await conn.fetchval(q, symbol, resolution, is_mark)
        return dt_to_s(ts) if ts else None

    async def candles_between(
        self, symbol: str, resolution: str, start_s: int, end_s: int, *, is_mark: bool = False
    ) -> list[dict[str, Any]]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT ts, open, high, low, close, volume, source, closed FROM candles "
                "WHERE symbol = $1 AND resolution = $2 AND is_mark = $3 AND ts >= $4 AND ts < $5 "
                "ORDER BY ts",
                symbol, resolution, is_mark, s_to_dt(start_s), s_to_dt(end_s),
            )  # fmt: skip
        out = []
        for r in rows:
            d = dict(r)
            d["start_s"] = dt_to_s(d.pop("ts"))
            out.append(d)
        return out


def candle_from_rest(symbol: str, resolution: str, row: dict[str, Any], is_mark: bool) -> Candle:
    vol = row.get("volume")
    return Candle(
        symbol=symbol,
        resolution=resolution,
        start_s=int(row["time"]),
        open=Decimal(str(row["open"])),
        high=Decimal(str(row["high"])),
        low=Decimal(str(row["low"])),
        close=Decimal(str(row["close"])),
        volume=None if vol is None else Decimal(str(vol)),
        is_mark=is_mark,
        closed=True,
    )
