"""Years of 1-minute history from Bybit's public trade archive, for backtests only.

    bash scripts/server.sh bybit-load [SYMBOLS] [FROM]   # e.g. BTCUSD,XAUTUSD 2022-01-01
    bash scripts/server.sh bybit-check [SYMBOLS] [DAYS]  # is it close to Delta's own candles?
    bash scripts/server.sh bybit-forget [SYMBOLS]        # delete it all

2020 to 2023 as ready-made 5m candles (`load_early`, 8 MB) is loaded by the idea desk itself.

Delta keeps 1-minute trade candles for about 40 days; Bybit's archive (public.bybit.com/trading,
one gzip CSV of every trade per UTC day: timestamp in seconds, symbol, side, size, price, ...)
goes back to 2020 for bitcoin and 2025 for XAUT gold. Each day is downloaded, turned into 1m
OHLCV candles and stored in `candles` under its own name, `BYBIT:<Delta symbol>`, source
'bybit', so it never mixes with Delta's own candles, the chart, the live agents or the bot.
Volume is converted to Delta contracts (size / contract value) but it is Bybit's volume.

Measured on 2026-11-25, 12-10 and 12-16: BTCUSDT closes within 0.01 % of Delta's BTCUSD
(median), 1-minute return correlation 0.995; XAUTUSDT sits a steady ~0.12 % below Delta's
XAUTUSD and, past that gap, within $0.45 (median), 15-minute correlation 0.995. `bybit-check`
repeats this on the stored Bybit candles against Delta's production 1m candles (the last ~30
days, all Delta keeps); backtest on it only after it says CLOSE.

Use: personal backtesting. Bybit's API terms forbid commercial exploitation; the data stays on
this server, is never shown raw or passed on, and `bybit-forget` deletes it. Read-only:
nothing here places orders or touches Delta.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import itertools
import os
import re
import statistics as st
import sys
import tempfile
import time
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

ARCHIVE = "https://public.bybit.com/trading/{pair}/"
PAIRS = {"BTCUSD": "BTCUSDT", "XAUTUSD": "XAUTUSDT"}  # Delta symbol -> Bybit linear perpetual
CONTRACT = {"BTCUSD": 0.001, "XAUTUSD": 0.001}  # Delta contract value (/v2/products)
SOURCE = "bybit"
PARALLEL = max(2, min(3, os.cpu_count() or 2))  # days at once, parsed in processes; /tmp is RAM

# bybit-check: CLOSE when, past the average gap, closes agree and 15m moves agree
OK_RESID_PCT = 0.05  # median |close - Delta close| after removing the average gap, %
OK_CORR15 = 0.98  # correlation of 15-minute returns
OK_DIR15 = 0.93  # share of 15-minute bars moving the same way


def proxy(sym: str) -> str:
    return f"BYBIT:{sym}"


@dataclass
class Min:
    """One minute being built. Bybit files are oldest-first or newest-first (both seen), and
    whole-second timestamps tie, so open/close keep both tie-breaks until the order is known."""

    t_lo: float
    t_hi: float
    o_a: float  # open if the file is oldest-first: first row at the lowest time
    o_d: float  # open if newest-first: last row at the lowest time
    c_a: float  # close if oldest-first: last row at the highest time
    c_d: float  # close if newest-first: first row at the highest time
    h: float
    lo: float
    v: float


def minutes_from_trades(rows: Iterable[list[str]], contract: float) -> list[tuple[Any, ...]]:
    """1m candles (minute start s, open, high, low, close, volume in contracts) from Bybit trade
    rows without the header: [timestamp, symbol, side, size, price, ...]. Pure."""
    out: dict[int, Min] = {}
    first = last = None
    for r in rows:
        ts, px, size = float(r[0]), float(r[4]), float(r[3])
        if first is None:
            first = ts
        last = ts
        t = int(ts // 60) * 60
        m = out.get(t)
        if m is None:
            out[t] = Min(ts, ts, px, px, px, px, px, px, size)
            continue
        if ts < m.t_lo:
            m.t_lo, m.o_a, m.o_d = ts, px, px
        elif ts == m.t_lo:
            m.o_d = px
        if ts > m.t_hi:
            m.t_hi, m.c_a, m.c_d = ts, px, px
        elif ts == m.t_hi:
            m.c_a = px
        m.h, m.lo = max(m.h, px), min(m.lo, px)
        m.v += size
    newest_first = first is not None and last is not None and last < first
    return [
        (t, m.o_d if newest_first else m.o_a, m.h, m.lo, m.c_d if newest_first else m.c_a,
         round(m.v / contract, 6))
        for t, m in sorted(out.items())
    ]  # fmt: skip


def archive_days(html: str, pair: str) -> list[date]:
    """Days listed in the archive's directory page."""
    return sorted(date.fromisoformat(d) for d in re.findall(
        rf'href="{re.escape(pair)}(\d{{4}}-\d{{2}}-\d{{2}})\.csv\.gz"', html))  # fmt: skip


def to_fetch(listed: list[date], stored: dict[date, int], since: date | None,
             today: date) -> list[date]:  # fmt: skip
    """Days still to load: listed, from `since`, not stored yet. The last two finished days are
    always (re)loaded, since the newest file may have been written mid-day."""
    recent = today - timedelta(days=2)
    return [d for d in listed if d < today and (since is None or d >= since)
            and (d >= recent or not stored.get(d))]  # fmt: skip


# ----------------------------------------------------------------------------- loading

UPSERT = """
INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume, source,
                     closed, updated_at)
VALUES ($1, '1m', false, $2, $3, $4, $5, $6, $7, 'bybit', true, now())
ON CONFLICT (symbol, resolution, is_mark, ts) DO UPDATE SET
    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low, close = EXCLUDED.close,
    volume = EXCLUDED.volume, source = EXCLUDED.source, updated_at = now()
"""


async def stored_days(pool: Any, sym: str) -> dict[date, int]:
    rows = await pool.fetch(
        "SELECT (date_trunc('day', ts AT TIME ZONE 'UTC'))::date AS d, count(*) AS n FROM candles"
        " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark GROUP BY 1",
        proxy(sym),
    )
    return {r["d"]: int(r["n"]) for r in rows}


async def store(pool: Any, sym: str, bars: list[tuple[Any, ...]]) -> None:
    name = proxy(sym)
    async with pool.acquire() as con:
        await con.executemany(UPSERT, [
            (name, datetime.fromtimestamp(t, UTC), o, h, lo, c, v) for t, o, h, lo, c, v in bars
        ])  # fmt: skip


def _parse(path: str, contract: float) -> list[tuple[Any, ...]]:
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        next(rows, None)  # header
        return minutes_from_trades(rows, contract)


async def day_bars(c: httpx.AsyncClient, sym: str, day: date,
                   procs: ProcessPoolExecutor | None = None) -> list[tuple[Any, ...]]:  # fmt: skip
    pair = PAIRS[sym]
    url = f"{ARCHIVE.format(pair=pair)}{pair}{day.isoformat()}.csv.gz"
    fd, path = tempfile.mkstemp(suffix=".csv.gz")
    try:
        with os.fdopen(fd, "wb") as f:
            async with c.stream("GET", url) as r:
                r.raise_for_status()
                async for chunk in r.aiter_bytes(1 << 20):
                    f.write(chunk)
        if procs is None:
            return await asyncio.to_thread(_parse, path, CONTRACT[sym])
        return await asyncio.get_running_loop().run_in_executor(procs, _parse, path, CONTRACT[sym])
    finally:
        os.unlink(path)


async def load_symbol(pool: Any, c: httpx.AsyncClient, sym: str, since: date | None,
                      today: date, procs: ProcessPoolExecutor | None = None) -> int:  # fmt: skip
    pair = PAIRS[sym]
    r = await c.get(ARCHIVE.format(pair=pair))
    r.raise_for_status()
    listed = archive_days(r.text, pair)
    days = to_fetch(listed, await stored_days(pool, sym), since, today)
    print(f"{sym}: Bybit {pair} has {len(listed)} days"
          f" ({listed[0] if listed else '-'} .. {listed[-1] if listed else '-'});"
          f" loading {len(days)}", flush=True)  # fmt: skip
    sem, t0 = asyncio.Semaphore(PARALLEL), time.monotonic()
    done = bad = 0

    async def one(d: date) -> None:
        nonlocal done, bad
        async with sem:
            for attempt in range(3):
                try:
                    await store(pool, sym, await day_bars(c, sym, d, procs))
                    break
                except Exception as e:
                    if attempt == 2:
                        bad += 1
                        print(f"  {sym} {d}: failed ({e}); run again to retry", flush=True)
                    else:
                        await asyncio.sleep(5 * (attempt + 1))
            done += 1
            if done % 25 == 0 or done == len(days):
                print(f"  {sym}: {done}/{len(days)} days, {time.monotonic() - t0:.0f}s",
                      flush=True)  # fmt: skip

    await asyncio.gather(*(one(d) for d in days))
    return bad


async def load(pool: Any, syms: list[str], since: date | None) -> int:
    today = datetime.now(UTC).date()
    with ProcessPoolExecutor(PARALLEL) as procs:
        async with httpx.AsyncClient(timeout=300, follow_redirects=True) as c:
            return sum([await load_symbol(pool, c, sym, since, today, procs) for sym in syms])


# ------------------------------------------------------------------- 2020 to 2023, as 5m candles

KLINES = "https://public.bybit.com/kline_for_metatrader4/{pair}/{year}/"
# its times are 3 hours ahead of UTC, all year: checked on 2026-12-26 against the raw trades of
# eight days from 2020 to 2023 (every high and low equal) and against Delta in January 2025
KLINE_AHEAD_S = 3 * 3600
EARLY = (datetime(2020, 4, 1, tzinfo=UTC), datetime(2023, 12, 1, tzinfo=UTC))  # without a gap
EARLY_SYMS = ("BTCUSD",)


def klines(text: str, contract: float) -> list[tuple[Any, ...]]:
    """(ts, open, high, low, close, volume in contracts) from one monthly file. Pure."""
    out = []
    for r in csv.reader(text.splitlines()):
        t = datetime.strptime(r[0], "%Y.%m.%d %H:%M").replace(tzinfo=UTC)
        t -= timedelta(seconds=KLINE_AHEAD_S)
        o, h, lo, c, v = map(float, r[1:6])
        if not 0 < lo <= min(o, c) <= max(o, c) <= h:
            raise ValueError(f"bad candle at {r[0]}")
        if EARLY[0] <= t < EARLY[1]:
            out.append((t, o, h, lo, c, round(v / contract, 6)))
    return out


async def early_count(pool: Any, sym: str) -> int:
    return int(await pool.fetchval(
        "SELECT count(*) FROM candles WHERE symbol = $1 AND resolution = '5m' AND NOT is_mark"
        " AND ts >= $2 AND ts < $3", proxy(sym), *EARLY,
    ))  # fmt: skip


async def load_early(pool: Any, sym: str, c: httpx.AsyncClient | None = None) -> bool:
    """Store the 5m candles of EARLY, once. True when they are all there."""
    want = int((EARLY[1] - EARLY[0]).total_seconds()) // 300 - 36  # the first 3 hours are missing
    if await early_count(pool, sym) >= want:
        return True
    pair = PAIRS[sym]
    client = c or httpx.AsyncClient(timeout=120, follow_redirects=True)
    try:
        for year in range(EARLY[0].year, EARLY[1].year + 1):
            base = KLINES.format(pair=pair, year=year)
            page = await client.get(base)
            page.raise_for_status()
            for name in sorted(set(re.findall(rf"{pair}_5_[\d-]+_[\d-]+\.csv\.gz", page.text))):
                r = await client.get(base + name)
                r.raise_for_status()
                bars = klines(gzip.decompress(r.content).decode(), CONTRACT[sym])
                await pool.executemany(
                    UPSERT.replace("'1m'", "'5m'"), [(proxy(sym), *b) for b in bars]
                )
    finally:
        if c is None:
            await client.aclose()
    return await early_count(pool, sym) >= want


# ----------------------------------------------------------------------------- checking


def compare(bybit: dict[int, float], delta: dict[int, float]) -> dict[str, Any]:
    """Closes by minute start (s) -> how close Bybit is to Delta. Pure."""
    common = sorted(set(bybit) & set(delta))
    if len(common) < 120:
        return {"common": len(common)}
    gap = st.fmean(bybit[t] / delta[t] - 1 for t in common)
    resid = sorted(abs(bybit[t] / (1 + gap) / delta[t] - 1) * 100 for t in common)
    q = [t for t in common if t % 900 == 0]
    pairs = [(a, b) for a, b in itertools.pairwise(q) if b - a == 900]
    rb = [bybit[b] / bybit[a] - 1 for a, b in pairs]
    rd = [delta[b] / delta[a] - 1 for a, b in pairs]
    corr = st.correlation(rb, rd) if len(rb) > 2 and st.pstdev(rb) and st.pstdev(rd) else 0.0
    same = sum((x > 0) == (y > 0) for x, y in zip(rb, rd, strict=True) if x and y)
    moved = sum(1 for x, y in zip(rb, rd, strict=True) if x and y)
    return {
        "common": len(common), "days": round((common[-1] - common[0]) / 86400, 1),
        "gap_pct": round(gap * 100, 4), "resid_med_pct": round(st.median(resid), 4),
        "resid_p95_pct": round(resid[int(0.95 * (len(resid) - 1))], 4),
        "corr15": round(corr, 4), "dir15": round(same / moved, 4) if moved else None,
    }  # fmt: skip


def verdict(r: dict[str, Any]) -> str:
    if r["common"] < 120:
        return "NO OVERLAP: load the last 30 days first (bybit-load)"
    good = (r["resid_med_pct"] <= OK_RESID_PCT and r["corr15"] >= OK_CORR15
            and (r["dir15"] or 0) >= OK_DIR15)  # fmt: skip
    return "CLOSE: fit for backtesting" if good else "DIFFERENT: don't backtest on it"


async def bybit_closes(pool: Any, sym: str, since: datetime) -> dict[int, float]:
    rows = await pool.fetch(
        "SELECT extract(epoch FROM ts)::bigint AS t, close FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND NOT is_mark AND ts >= $2",
        proxy(sym),
        since,
    )
    return {int(r["t"]): float(r["close"]) for r in rows}


async def delta_closes(c: httpx.AsyncClient, sym: str, days: int, today: date) -> dict[int, float]:
    """Delta's own 1m TRADE candles from the production public API (real prices; the server's
    stored candles are testnet's, which spike). Read-only market data, no key."""
    from engine.scripts.tardis_check import delta_rows

    out: dict[int, float] = {}
    for i in range(days, 0, -1):
        for r in await delta_rows(c, sym, today - timedelta(days=i)):
            out[int(r["time"])] = float(r["close"])
    return out


async def check(pool: Any, syms: list[str], days: int) -> int:
    days = max(1, min(days, 38))  # Delta keeps 1m trade candles for about 40 days
    today = datetime.now(UTC).date()
    since = datetime(today.year, today.month, today.day, tzinfo=UTC) - timedelta(days=days)
    bad = 0
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as c:
        for sym in syms:
            mine = await bybit_closes(pool, sym, since)
            r = compare(mine, await delta_closes(c, sym, days, today))
            v = verdict(r)
            bad += not v.startswith("CLOSE")
            print(f"\n{proxy(sym)} vs Delta {sym} (production prices), last {days} days: {v}")
            if r["common"] >= 120:
                print(f"  minutes compared: {r['common']} over {r['days']} days")
                print(f"  average gap: Bybit {r['gap_pct']:+.3f}% vs Delta")
                print(f"  past the gap, closes differ by {r['resid_med_pct']:.3f}% (median),"
                      f" {r['resid_p95_pct']:.3f}% (95th percentile)")  # fmt: skip
                print(f"  15-minute moves: correlation {r['corr15']}, same direction"
                      f" {(r['dir15'] or 0) * 100:.1f}%")  # fmt: skip
    return 1 if bad else 0


async def forget(pool: Any, syms: list[str]) -> None:
    for sym in syms:
        n = await pool.execute(
            "DELETE FROM candles WHERE symbol = $1 AND source = $2", proxy(sym), SOURCE
        )
        print(f"{proxy(sym)}: {n}")


# ----------------------------------------------------------------------------- main


def symbols(arg: str) -> list[str]:
    out = [s.strip().upper() for s in arg.split(",") if s.strip()]
    unknown = [s for s in out if s not in PAIRS]
    if unknown:
        raise SystemExit(f"no Bybit pair for {', '.join(unknown)} (known: {', '.join(PAIRS)})")
    return out


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    lo = sub.add_parser("load", help="download and store (resumable)")
    lo.add_argument("symbols", nargs="?", default=",".join(PAIRS))
    lo.add_argument("since", nargs="?", help="first day, YYYY-MM-DD (default: all)")
    ch = sub.add_parser("check", help="compare with Delta's stored 1m candles")
    ch.add_argument("symbols", nargs="?", default=",".join(PAIRS))
    ch.add_argument("days", nargs="?", type=int, default=30)
    fo = sub.add_parser("forget", help="delete the Bybit candles")
    fo.add_argument("symbols", nargs="?", default=",".join(PAIRS))
    a = ap.parse_args(argv)

    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    syms = symbols(a.symbols)
    pool = await connect_pool(get_settings().postgres_dsn)
    try:
        if a.cmd == "load":
            bad = await load(pool, syms, date.fromisoformat(a.since) if a.since else None)
            print("done" + (f"; {bad} days failed, run again to retry" if bad else ""))
            return 1 if bad else 0
        if a.cmd == "check":
            return await check(pool, syms, a.days)
        await forget(pool, syms)
        return 0
    finally:
        await pool.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
