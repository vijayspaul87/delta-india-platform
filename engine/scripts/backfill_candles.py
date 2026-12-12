"""Backfill historical OHLC candles from Delta REST into the candles table.

    uv run python -m engine.scripts.backfill_candles --symbols BTCUSD,ETHUSD \
        --resolutions 1m,1h --days 30 [--mark]

Idempotent and resumable: candles are upserted, and with --resume (default) each series
starts from the last stored candle instead of re-downloading. Only closed candles are stored.
Public endpoint, no API key needed.
"""

from __future__ import annotations

import argparse
import asyncio
import time

from engine.common.config import get_settings
from engine.common.db import connect_pool, migrate
from engine.common.delta.client import DeltaClient
from engine.common.logging import setup_logging
from engine.common.marketdata.backfill import REST_RESOLUTIONS, backfill_candles
from engine.common.marketdata.events import RES_SECONDS
from engine.common.marketdata.report import collapse, missing_starts
from engine.common.marketdata.store import MarketDataStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--symbols", required=True, help="comma-separated, e.g. BTCUSD,ETHUSD")
    p.add_argument("--resolutions", default="1m", help="comma-separated, e.g. 1m,5m,1h,1d")
    p.add_argument("--days", type=float, default=7.0, help="how far back to go")
    p.add_argument("--mark", action="store_true", help="also backfill mark price candles")
    p.add_argument("--no-resume", dest="resume", action="store_false",
                   help="re-download the whole window (default: only what is missing)")  # fmt: skip
    return p.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    setup_logging(settings.log_level, "console")
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    store = MarketDataStore(pool)
    now_s = int(time.time())
    window_start = now_s - int(args.days * 86400)
    total = 0
    async with DeltaClient.from_settings(settings) as client:
        for symbol in [s.strip() for s in args.symbols.split(",") if s.strip()]:
            for res in [r.strip() for r in args.resolutions.split(",") if r.strip()]:
                for is_mark in [False, True] if args.mark else [False]:
                    if res not in REST_RESOLUTIONS:
                        print(f"{symbol:>20} {res:>4}: skipped, Delta does not offer {res}")
                        continue
                    n = 0
                    if args.resume:
                        # only what is missing in the window: older history and newer gaps
                        rs = RES_SECONDS[res]
                        end = (now_s // rs) * rs
                        rows = await store.candles_between(
                            symbol, res, window_start, end, is_mark=is_mark
                        )
                        stored = {int(r["start_s"]) for r in rows}
                        for a, b in collapse(missing_starts(stored, window_start, end, rs), rs):
                            n += await backfill_candles(
                                client, store, symbol, res, a, b + rs, is_mark=is_mark,
                                now_s=now_s,
                            )  # fmt: skip
                    else:
                        n = await backfill_candles(
                            client, store, symbol, res, window_start, now_s, is_mark=is_mark,
                            now_s=now_s,
                        )  # fmt: skip
                    total += n
                    label = f"MARK:{symbol}" if is_mark else symbol
                    print(f"{label:>20} {res:>4}: {n} candles")
    await pool.close()
    print(f"done: {total} candles upserted")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
