"""Backtest the multi-timeframe trend strategy on stored or downloaded 1m candles.

    uv run python -m engine.scripts.backtest_mtf --json candles_1m.json
    uv run python -m engine.scripts.backtest_mtf --db --symbol BTCUSD --days 120 --ltf 7

`--json` reads a list of {time, open, high, low, close, volume} 1m candles (as Delta's
/v2/history/candles returns them); `--db` reads the candles table. Bars are built from 1m and
aligned to midnight UTC (the same rule as the chart). `--params` takes a JSON object of
MtfParams overrides. `--split` sets the out-of-sample share (default the last third).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from engine.backtest.report import report
from engine.backtest.sim import SimConfig, sim_config, simulate
from engine.strategies.mtf import MtfParams, evaluate
from engine.strategies.ta import Bar, resample


def load_json(path: str) -> list[Bar]:
    rows = json.loads(Path(path).read_text())
    bars = [
        Bar(int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]),
            float(r["close"]), float(r.get("volume") or 0))
        for r in rows
    ]  # fmt: skip
    return sorted(bars, key=lambda b: b.time)


async def load_db(symbol: str, days: int) -> list[Bar]:
    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    pool = await connect_pool(get_settings().postgres_dsn)
    try:
        rows = await pool.fetch(
            "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1 AND"
            " resolution = '1m' AND NOT is_mark AND ts > now() - make_interval(days => $2)"
            " ORDER BY ts",
            symbol,
            days,
        )
    finally:
        await pool.close()
    return [
        Bar(int(r["ts"].timestamp()), float(r["open"]), float(r["high"]), float(r["low"]),
            float(r["close"]), float(r["volume"] or 0))
        for r in rows
    ]  # fmt: skip


def run(one_min: list[Bar], params: MtfParams, sim: SimConfig, split: float) -> dict[str, Any]:
    ltf = resample(one_min, params.ltf_minutes)
    htf = resample(one_min, params.htf_minutes)
    if ltf and ltf[-1].time + params.ltf_minutes * 60 > one_min[-1].time + 60:
        ltf = ltf[:-1]  # drop the unfinished last bar
    ev = evaluate(ltf, htf, params)
    res = simulate(ltf, ev, sim)
    split_time = ltf[int(len(ltf) * (1 - split))].time if ltf else None
    out = report(res, split_time)
    out["config"] = {"params": params.__dict__, "risk_pct": sim.risk_pct, "bars": len(ltf)}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--json", help="1m candles JSON file")
    ap.add_argument("--db", action="store_true", help="read 1m candles from the database")
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--ltf", type=int, help="lower timeframe in minutes (default 7)")
    ap.add_argument("--htf", type=int, help="higher timeframe in minutes (default 240)")
    ap.add_argument("--params", default="{}", help="JSON MtfParams overrides")
    ap.add_argument("--risk", type=float, default=1.0, help="risk per trade, % of equity")
    ap.add_argument("--split", type=float, default=1 / 3, help="out-of-sample share")
    ap.add_argument("--out", help="write the full report as JSON here")
    a = ap.parse_args(argv)
    if not a.json and not a.db:
        ap.error("give --json FILE or --db")
    one_min = load_json(a.json) if a.json else asyncio.run(load_db(a.symbol, a.days))
    params = MtfParams.from_params(
        {**json.loads(a.params), "ltf_minutes": a.ltf, "htf_minutes": a.htf}
    )
    sim = sim_config(params, risk_pct=a.risk)
    out = run(one_min, params, sim, a.split)
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2))
    summary: dict[str, Any] = {
        k: out[k] for k in ("all", "in_sample", "out_of_sample", "exits") if k in out
    }
    summary["by_setup"] = {k: v for k, v in out["by_setup"].items() if ":" not in k}
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
