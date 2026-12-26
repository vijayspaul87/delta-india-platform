"""The app's own bots on years nobody tuned them on: bitcoin, June 2020 to November 2023.

    python -m engine.scripts.old_years [folder]     # about 5 minutes on 4 cores; folder: keep files

Bybit's ready-made 1m candles (engine/scripts/bybit_history.py, 27 MB) go through the same
backtests as Jarvis's lab, with the DEFAULT settings of each strategy, one calendar year at a time
(40 days of warm-up each). R after fees, GST and slippage; funding is left out. The result is
engine/analysis/old_years.json, which the app shows (engine/analysis/oldyears.py), and
expected.json: every trade of the bots under test, for the worst-drop check (worstdrop.py). Run it
again after changing a strategy's default settings or its signals. Research: no database, no orders.
"""

from __future__ import annotations

import gzip
import os
import re
import statistics
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from engine.common import jsonx
from engine.scripts import bybit_history as bh
from engine.strategies.registry import KEPT, WIDE_STRATEGY

OUT = Path(__file__).parents[1] / "analysis" / "old_years.json"
SYM = "BTCUSD"
INFO = {"cv": 0.001, "tick": 0.5, "maker": 0.0002, "taker": 0.0005}
YEARS = {
    2020: (datetime(2020, 6, 1, tzinfo=UTC), datetime(2021, 1, 1, tzinfo=UTC)),
    2021: (datetime(2021, 1, 1, tzinfo=UTC), datetime(2022, 1, 1, tzinfo=UTC)),
    2022: (datetime(2022, 1, 1, tzinfo=UTC), datetime(2023, 1, 1, tzinfo=UTC)),
    2023: (datetime(2023, 1, 1, tzinfo=UTC), bh.EARLY[1]),
}
PARTS = ("ideas", "bots", "rest")  # the slowest first


def download(folder: Path) -> None:
    pair = bh.PAIRS[SYM]
    with httpx.Client(timeout=120, follow_redirects=True) as c:
        for year in YEARS:
            base = bh.KLINES.format(pair=pair, year=year)
            page = c.get(base).raise_for_status().text
            for name in sorted(set(re.findall(rf"{pair}_1_[\d-]+_[\d-]+\.csv\.gz", page))):
                if not (folder / name).exists():
                    (folder / name).write_bytes(c.get(base + name).raise_for_status().content)


def minutes(folder: Path, start: float, end: float) -> list[Any]:
    from engine.strategies.ta import Bar

    out = {}
    for f in sorted(folder.glob("*_1_*.csv.gz")):
        first = datetime.fromisoformat(f.name.split("_1_")[1][:10]).replace(tzinfo=UTC).timestamp()
        if first > end + 86400 or first < start - 32 * 86400:
            continue
        for t, *ohlcv in bh.klines(gzip.decompress(f.read_bytes()).decode(), INFO["cv"]):
            s = int(t.timestamp())
            if start <= s < end:
                out[s] = Bar(s, *ohlcv)
    return [out[t] for t in sorted(out)]


def job(a: tuple[Path, int, str]) -> tuple[int, dict[str, list[float]]]:
    from engine.autopilot.profiles import PROFILES
    from engine.jarvis import lab
    from engine.strategies.registry import SCHEMAS

    folder, year, part = a
    start, end = (int(t.timestamp()) for t in YEARS[year])
    one = minutes(folder, start - lab.WARMUP_DAYS * 86400, end)
    if part == "ideas":
        return year, lab._ideas(one, start, INFO, 7)
    if part == "bots":
        return year, {n: lab._mtf(one, n, {**d, "symbol": SYM}, INFO["cv"], start)
                      for n, (_, d) in SCHEMAS.items()}  # fmt: skip
    ap = lab._autopilot(one, SYM, PROFILES[SYM].exits, INFO, (end - start) // 86400)
    return year, {
        "autopilot": [r for rs in ap.values() for r in rs],
        "frvp_poc": lab._frvp(one, INFO["cv"], start),
        **lab.smc_trades(one, start, INFO),
    }


def row(years: dict[int, list[float]]) -> dict[str, Any]:
    rs = [r for y in sorted(years) for r in years[y]]
    n, m = len(rs), statistics.fmean(rs) if rs else 0.0
    sd = statistics.stdev(rs) if n > 1 else 0.0
    return {"trades": n, "avg_r": round(m, 3), "t": round(m / (sd / n**0.5), 1) if sd else 0.0,
            "years": {str(y): [len(v), round(statistics.fmean(v), 2) if v else None]
                      for y, v in sorted(years.items())}}  # fmt: skip


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(argv[0]) if argv else Path(tmp)
        folder.mkdir(parents=True, exist_ok=True)
        download(folder)
        found: dict[str, dict[int, list[float]]] = {}
        jobs = [(folder, y, p) for p in PARTS for y in YEARS]
        with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
            for year, part in ex.map(job, jobs):
                for name, rs in part.items():
                    found.setdefault(name, {})[year] = rs
    kept = {k: [round(r, 3) for y in sorted(found[k]) for r in found[k][y]] for k in KEPT}
    OUT.with_name("expected.json").write_bytes(jsonx.dumps(kept) + b"\n")
    # Confluence with room was tuned on these very years: not shown as if it were a fair test
    rows = {k: row(v) for k, v in sorted(found.items()) if k != WIDE_STRATEGY}
    OUT.write_bytes(jsonx.dumps({"made": f"{datetime.now(UTC):%Y-%m-%d}", "rows": rows}) + b"\n")
    for k, r in rows.items():
        print(f"{k:20} {r['trades']:5} x {r['avg_r']:+.3f}R t {r['t']:+.1f} {r['years']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
