"""Is Tardis.dev's Delta India data accurate? Compare it with Delta's own candles, minute by minute.

Read-only; run on the server (it needs datasets.tardis.dev and api.india.delta.exchange):

    bash scripts/server.sh tardis-check [YYYY-MM-DD] [SYMBOLS]

For each symbol it downloads Tardis's `trades` CSV for one UTC day (docs.tardis.dev,
"Downloadable CSV files": columns exchange, symbol, timestamp (exchange time, microseconds),
local_timestamp, id, side, price, amount; the first day of each month needs no API key, other
days need TARDIS_API_KEY), builds 1-minute OHLCV candles from the trades, and fetches Delta's
own 1-minute TRADE candles for the same day from the production public API
(/v2/history/candles; public market data, no key, no order path). Then, per minute present in
both: open / high / low / close equal (within a tick), volume close, and the minutes only one
side has. A verdict line says whether the data is good enough to backtest on.

Delta keeps 1-minute trade candles for about 40 days, so pick a day inside that window (the 1st
of the current month is free on Tardis and usually is).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import io
import os
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from engine.common.config import DELTA_INDIA_REST_URLS

TARDIS = "https://datasets.tardis.dev/v1/delta-india/trades/{y:04d}/{m:02d}/{d:02d}/{sym}.csv.gz"
DELTA = DELTA_INDIA_REST_URLS["production"]  # real prices; read-only public endpoint
OK_MATCH = 0.99  # share of common minutes whose OHLC must agree
OK_VOLUME = 0.02  # total volume within 2 %


@dataclass
class Bar:
    t: int  # minute start, epoch seconds
    o: float
    h: float
    lo: float
    c: float
    v: float
    n: int = 0  # trades in the minute (Tardis side)


def bars_from_trades(rows: list[dict[str, str]]) -> dict[int, Bar]:
    """1-minute OHLCV from Tardis trade rows (by exchange timestamp, in time order)."""
    out: dict[int, Bar] = {}
    for r in sorted(rows, key=lambda r: (int(r["timestamp"]), r.get("id") or "")):
        t = int(r["timestamp"]) // 60_000_000 * 60
        px, amt = float(r["price"]), float(r["amount"])
        b = out.get(t)
        if b is None:
            out[t] = Bar(t, px, px, px, px, amt, 1)
        else:
            b.h, b.lo, b.c = max(b.h, px), min(b.lo, px), px
            b.v += amt
            b.n += 1
    return out


def bars_from_delta(rows: list[dict[str, Any]]) -> dict[int, Bar]:
    return {
        int(r["time"]): Bar(int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]),
                            float(r["close"]), float(r.get("volume") or 0))
        for r in rows
    }  # fmt: skip


def compare(tardis: dict[int, Bar], delta: dict[int, Bar], tick: float) -> dict[str, Any]:
    """Minute-by-minute agreement (pure)."""
    common = sorted(set(tardis) & set(delta))
    tol = tick / 2 + 1e-9
    worst: list[tuple[float, int, str]] = []
    ohlc_ok = vol_ok = 0
    for t in common:
        a, b = tardis[t], delta[t]
        diffs = {k: abs(getattr(a, k) - getattr(b, k)) for k in ("o", "h", "lo", "c")}
        if all(d <= tol for d in diffs.values()):
            ohlc_ok += 1
        else:
            k = max(diffs, key=lambda x: diffs[x])
            worst.append((diffs[k], t, k))
        if abs(a.v - b.v) <= max(1e-9, 0.01 * max(a.v, b.v)):
            vol_ok += 1
    tv, dv = sum(tardis[t].v for t in common), sum(delta[t].v for t in common)
    n = len(common)
    worst.sort(reverse=True)
    return {
        "tardis_minutes": len(tardis), "delta_minutes": len(delta), "common": n,
        "only_tardis": len(set(tardis) - set(delta)), "only_delta": len(set(delta) - set(tardis)),
        "ohlc_match": round(ohlc_ok / n, 4) if n else None,
        "volume_match": round(vol_ok / n, 4) if n else None,
        "volume_ratio": round(tv / dv, 4) if dv else None,
        "trades": sum(b.n for b in tardis.values()),
        "worst": [(datetime.fromtimestamp(t, UTC).strftime("%H:%M"), k, round(d, 6))
                  for d, t, k in worst[:5]],
    }  # fmt: skip


def verdict(r: dict[str, Any]) -> str:
    if not r["common"]:
        return "NO OVERLAP: nothing to compare (is the day inside Delta's ~40-day 1m window?)"
    good = (r["ohlc_match"] or 0) >= OK_MATCH and r["volume_ratio"] is not None and abs(
        r["volume_ratio"] - 1) <= OK_VOLUME  # fmt: skip
    return ("ACCURATE: fit for backtesting" if good else
            "DIFFERENT: check the worst minutes before trusting it")  # fmt: skip


async def tardis_rows(c: httpx.AsyncClient, sym: str, day: date, key: str) -> list[dict[str, str]]:
    url = TARDIS.format(y=day.year, m=day.month, d=day.day, sym=sym)
    r = await c.get(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    if r.status_code != 200:
        raise RuntimeError(f"Tardis {sym} {day}: HTTP {r.status_code} {r.text[:200]}")
    return list(csv.DictReader(io.StringIO(gzip.decompress(r.content).decode())))


async def delta_rows(c: httpx.AsyncClient, sym: str, day: date) -> list[dict[str, Any]]:
    start = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    out: list[dict[str, Any]] = []
    for s in range(start, start + 86400, 1000 * 60):  # 1000 minutes a call (limit 2000)
        r = await c.get(f"{DELTA}/v2/history/candles", params={
            "resolution": "1m", "symbol": sym, "start": s, "end": min(s + 1000 * 60, start + 86400)
            - 60})  # fmt: skip
        r.raise_for_status()
        out += r.json().get("result") or []
    return out


async def tick_size(c: httpx.AsyncClient, sym: str) -> float:
    r = await c.get(f"{DELTA}/v2/products/{sym}")
    r.raise_for_status()
    return float((r.json().get("result") or {}).get("tick_size") or 0.01)


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    first = datetime.now(UTC).date().replace(day=1)
    ap.add_argument("day", nargs="?", default=first.isoformat())
    ap.add_argument("symbols", nargs="?", default="BTCUSD,XAUTUSD")
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.day)
    if day >= datetime.now(UTC).date() or day < datetime.now(UTC).date() - timedelta(days=45):
        print(f"Pick a finished day in the last ~40 days (Delta's 1m history), not {day}.")
        return 2
    key = os.environ.get("TARDIS_API_KEY", "")
    bad = 0
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as c:
        for sym in a.symbols.split(","):
            sym = sym.strip().upper()
            try:
                t = bars_from_trades(await tardis_rows(c, sym, day, key))
                d = bars_from_delta(await delta_rows(c, sym, day))
                r = compare(t, d, await tick_size(c, sym))
            except Exception as e:
                print(f"{sym} {day}: could not compare: {e}")
                bad += 1
                continue
            v = verdict(r)
            bad += not v.startswith("ACCURATE")
            print(f"\n{sym} {day} (UTC)  {v}")
            print(f"  minutes: Tardis {r['tardis_minutes']}, Delta {r['delta_minutes']}, both"
                  f" {r['common']} (only Tardis {r['only_tardis']}, only Delta"
                  f" {r['only_delta']}); Tardis trades {r['trades']}")  # fmt: skip
            print(f"  OHLC equal (within a tick): {(r['ohlc_match'] or 0) * 100:.2f}% of minutes")
            print(f"  volume: within 1% in {(r['volume_match'] or 0) * 100:.2f}% of minutes;"
                  f" Tardis / Delta total {r['volume_ratio']}")  # fmt: skip
            for hhmm, k, diff in r["worst"]:
                print(f"  worst: {hhmm} {dict(o='open', h='high', lo='low', c='close')[k]}"
                      f" off by {diff}")  # fmt: skip
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
