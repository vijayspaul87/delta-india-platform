"""Phase 2 acceptance report: is the stored market data complete and does it match REST?

    uv run python -m engine.scripts.md_gap_report --hours 24 [--symbols BTCUSD,ETHUSD]

Checks, for the last N hours:
1. Every closed candle (per symbol, per resolution) is stored, with no holes.
2. Stored candles equal Delta's REST candles (open, high, low, close, volume).
3. WebSocket outages and order book resyncs recorded in data_gaps, and whether each outage
   was backfilled.
4. Trade ticks: count and the longest silence between ticks (info only; quiet markets
   can have legitimately long silences).
Exit code 0 = PASS, 1 = FAIL.
"""

from __future__ import annotations

import argparse
import asyncio
import time
from datetime import UTC, datetime

from engine.common.config import get_settings
from engine.common.db import connect_pool
from engine.common.delta.client import DeltaClient
from engine.common.marketdata.backfill import REST_RESOLUTIONS, fetch_closed_candles
from engine.common.marketdata.events import RES_SECONDS
from engine.common.marketdata.report import (
    SeriesReport,
    collapse,
    compare_with_rest,
    missing_starts,
)
from engine.common.marketdata.store import MarketDataStore, s_to_dt


def fmt(t: int) -> str:
    return datetime.fromtimestamp(t, tz=UTC).strftime("%Y-%m-%d %H:%M")


async def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--hours", type=float, default=24.0)
    p.add_argument("--symbols", default=settings.md_symbols)
    p.add_argument("--resolutions", default=settings.md_candle_resolutions)
    args = p.parse_args(argv)

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    resolutions = [r.strip() for r in args.resolutions.split(",") if r.strip() in REST_RESOLUTIONS]
    now_s = int(time.time())
    start_s = now_s - int(args.hours * 3600)
    pool = await connect_pool(settings.postgres_dsn)
    store = MarketDataStore(pool)
    reports: list[SeriesReport] = []

    print(f"Window: {fmt(start_s)} -> {fmt(now_s)} UTC ({args.hours}h)\n")
    async with DeltaClient.from_settings(settings) as client:
        for sym in symbols:
            for res in resolutions:
                rs = RES_SECONDS[res]
                last_closed = (now_s // rs) * rs - rs
                rows = await store.candles_between(sym, res, start_s, last_closed + rs)
                db = {r["start_s"]: r for r in rows}
                rest = await fetch_closed_candles(client, sym, res, start_s, now_s, now_s=now_s)
                rep = SeriesReport(sym, res)
                rep.missing = missing_starts(set(db), start_s, last_closed + rs, rs)
                rep.expected = len(range(-(-start_s // rs) * rs, last_closed + rs, rs))
                rep.mismatched = [t for t in compare_with_rest(db, rest) if t in db]
                reports.append(rep)
                status = "OK  " if rep.ok else "FAIL"
                print(f"[{status}] candles {sym} {res}: {rep.expected - len(rep.missing)}/"
                      f"{rep.expected} stored, {len(rep.mismatched)} differ from REST")  # fmt: skip
                for a, b in collapse(rep.missing, rs)[:10]:
                    print(f"         missing {fmt(a)} .. {fmt(b)}")

    async with pool.acquire() as conn:
        gaps = await conn.fetch(
            "SELECT feed, symbol, gap_start, gap_end, reason, backfilled FROM data_gaps "
            "WHERE gap_start >= $1 OR gap_end IS NULL OR gap_end >= $1 ORDER BY gap_start",
            s_to_dt(start_s),
        )
        tick_stats = await conn.fetch(
            "SELECT symbol, count(*) AS n, "
            "max(gap) AS longest FROM (SELECT symbol, ts - lag(ts) OVER "
            "(PARTITION BY symbol ORDER BY ts) AS gap FROM ticks WHERE ts >= $1) x "
            "GROUP BY symbol ORDER BY symbol",
            s_to_dt(start_s),
        )
    await pool.close()

    print("\nFeed outages / resyncs (data_gaps):")
    if not gaps:
        print("  none")
    unresolved = 0
    for g in gaps:
        end = g["gap_end"]
        dur = f"{(end - g['gap_start']).total_seconds():.1f}s" if end else "OPEN"
        flag = "backfilled" if g["backfilled"] else "not backfilled"
        if g["feed"] == "ws_public" and (end is None or not g["backfilled"]):
            unresolved += 1
        print(f"  {g['gap_start']:%Y-%m-%d %H:%M:%S} {g['feed']:<14} {dur:>9} {flag:<15} "
              f"{g['reason']}")  # fmt: skip

    print("\nTrade ticks (info):")
    for t in tick_stats:
        print(f"  {t['symbol']}: {t['n']} ticks, longest silence {t['longest']}")

    ok = all(r.ok for r in reports) and unresolved == 0 and bool(reports)
    print(f"\nPHASE 2 DATA CHECK: {'PASS' if ok else 'FAIL'}")
    if unresolved:
        print(f"  {unresolved} public feed outage(s) open or not backfilled")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
