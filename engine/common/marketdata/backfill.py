"""Fetch closed candles from REST and store them (idempotent, resumable).

/v2/history/candles returns at most 2000 candles per call, newest first, and includes the
still-open candle; we only store candles that have fully closed.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from engine.common.config import DELTA_CANDLE_RESOLUTIONS
from engine.common.delta.client import DeltaClient
from engine.common.marketdata.events import RES_SECONDS
from engine.common.marketdata.store import MarketDataStore, candle_from_rest

log = logging.getLogger(__name__)

MAX_PER_CALL = 1900  # docs: max 2000; keep a margin
REST_RESOLUTIONS = set(DELTA_CANDLE_RESOLUTIONS)


def last_closed_start(resolution: str, now_s: int) -> int:
    res = RES_SECONDS[resolution]
    return (now_s // res) * res - res


def rest_symbol(symbol: str, is_mark: bool) -> str:
    return f"MARK:{symbol}" if is_mark else symbol


async def fetch_closed_candles(
    client: DeltaClient,
    symbol: str,
    resolution: str,
    start_s: int,
    end_s: int,
    *,
    is_mark: bool = False,
    now_s: int | None = None,
) -> list[dict[str, Any]]:
    """Closed candles with start in [start_s, end_s), oldest first."""
    if resolution not in REST_RESOLUTIONS:
        raise ValueError(f"resolution {resolution!r} not available from REST")
    res = RES_SECONDS[resolution]
    now = int(time.time()) if now_s is None else now_s
    end_s = min(end_s, last_closed_start(resolution, now) + res)
    cur = (start_s // res) * res
    rows: dict[int, dict[str, Any]] = {}
    while cur < end_s:
        chunk_end = min(cur + MAX_PER_CALL * res, end_s)
        got = await client.get_candles(rest_symbol(symbol, is_mark), resolution, cur, chunk_end)
        for r in got:
            t = int(r["time"])
            if cur <= t < chunk_end:
                rows[t] = r
        cur = chunk_end
    return [rows[t] for t in sorted(rows)]


async def backfill_candles(
    client: DeltaClient,
    store: MarketDataStore,
    symbol: str,
    resolution: str,
    start_s: int,
    end_s: int,
    *,
    is_mark: bool = False,
    now_s: int | None = None,
) -> int:
    rows = await fetch_closed_candles(
        client, symbol, resolution, start_s, end_s, is_mark=is_mark, now_s=now_s
    )
    candles = [candle_from_rest(symbol, resolution, r, is_mark) for r in rows]
    await store.upsert_candles(candles, "rest")
    return len(candles)


@dataclass
class VerifyResult:
    checked: int = 0
    missing_in_db: int = 0
    mismatched: int = 0
    revised: int = 0  # stored from REST earlier, and the exchange has changed it since


def _same(db_row: dict[str, Any], rest_row: dict[str, Any]) -> bool:
    for k in ("open", "high", "low", "close"):
        if Decimal(str(db_row[k])) != Decimal(str(rest_row[k])):
            return False
    rv, dv = rest_row.get("volume"), db_row.get("volume")
    return rv is None or dv is None or Decimal(str(rv)) == Decimal(str(dv))


async def verify_and_repair(
    client: DeltaClient,
    store: MarketDataStore,
    symbol: str,
    resolution: str,
    lookback: int = 5,
    *,
    is_mark: bool = False,
    now_s: int | None = None,
) -> VerifyResult:
    """Compare the last `lookback` closed candles in the DB with REST and store REST's.

    Live candles come from the WS feed; REST is the reference. Differences are counted (so
    feed quality is visible) and then repaired by upserting the REST candle.
    """
    now = int(time.time()) if now_s is None else now_s
    res = RES_SECONDS[resolution]
    last = last_closed_start(resolution, now)
    start = last - (lookback - 1) * res
    rest_rows = await fetch_closed_candles(
        client, symbol, resolution, start, last + res, is_mark=is_mark, now_s=now
    )
    db_rows = {
        r["start_s"]: r
        for r in await store.candles_between(symbol, resolution, start, last + res, is_mark=is_mark)
    }
    out = VerifyResult()
    write = []
    for r in rest_rows:
        out.checked += 1
        d = db_rows.get(int(r["time"]))
        if d is None:
            out.missing_in_db += 1
        elif d["source"] == "rest":
            if _same(d, r):
                continue
            out.revised += 1
        elif not _same(d, r):
            out.mismatched += 1
        write.append(r)
    await store.upsert_candles(
        [candle_from_rest(symbol, resolution, r, is_mark) for r in write], "rest"
    )
    return out
