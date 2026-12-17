"""FRVP POC retest backtest, on the server's own (real) candles:

    bash scripts/server.sh frvp-backtest            # BTCUSD and ETHUSD, last 180 days
    bash scripts/server.sh frvp-backtest 90         # last 90 days

The idea (engine/analysis/frvp.py): with the 4h trend, price pulls back to the FRVP 1 POC (the
chart's volume profile of the last big swing) and a 7m candle rejects it. Entry at the next
candle's open, stop beyond the POC, then the exits below; fees (with GST) and slippage in, as
the strategies' backtests (engine/backtest/sim.py). One position at a time, 1 % risk.

Prints one line per variant: trades, R per trade after fees, total R, win rate, drawdown and
the R per trade in each half of the period (an edge should hold in both). Judge it like the
other strategies: positive in both halves on both coins, with enough trades (30+). Read-only:
nothing is changed, no orders.
"""

from __future__ import annotations

import argparse
import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from engine.analysis.frvp import frvp_series, poc_retests
from engine.analysis.obsignals import WARMUP_DAYS, has_mark
from engine.backtest.report import stats
from engine.backtest.sim import Costs, SimConfig, simulate
from engine.common.config import get_settings
from engine.common.db import connect_pool
from engine.strategies.data import load_1m
from engine.strategies.mtf import Evaluation, Signal, evaluate
from engine.strategies.registry import OB_ZONES_7M_DEFAULTS
from engine.strategies.ta import Bar, resample

# (label, rr target, stop to entry at this R (0 = off))
VARIANTS = (
    ("2R target (as in paper)", 2.0, 0.0),
    ("2R, stop to entry at +1R", 2.0, 1.0),
    ("3R target", 3.0, 0.0),
    ("1.5R target", 1.5, 0.0),
)


def ideas(one: list[Bar], minutes: int, since: float) -> tuple[list[Bar], Evaluation, list[Any]]:
    """The POC retest ideas on `minutes` candles from `since` on, with the 4h trend and ATR
    the simulator needs."""
    p = replace(OB_ZONES_7M_DEFAULTS, ltf_minutes=minutes)
    ltf = resample(one, minutes)[:-1]  # the last candle may be forming
    ev = evaluate(ltf, resample(one, p.htf_minutes), p, resample(one, p.zone_minutes))
    z30 = resample(one, 30)[:-1]
    k0 = next((k for k, b in enumerate(z30) if b.time >= since - 3600), len(z30))
    fr = frvp_series(z30, resample(one, 15), from_k=k0)
    return ltf, ev, poc_retests(ltf, minutes, z30, fr, ev.htf_trend, since)


def run(
    ltf: list[Bar], ev: Evaluation, found: list[Any], rr: float, be: float, cv: float
) -> dict[str, Any]:
    by_time = {b.time: i for i, b in enumerate(ltf)}
    sig: list[Signal | None] = [None] * len(ltf)
    for x in found:
        i = by_time.get(int(x["time"]))
        if i is not None:
            side = 1 if x["side"] == "buy" else -1
            sig[i] = Signal(i, side, "frvp_poc", float(x["stop"]), 0.0, float(x["entry"]))
    cfg = SimConfig(rr=rr, breakeven_r=be, trail_atr=0.0, exit_on_htf_flip=False,
                    max_hold_bars=480, costs=Costs(contract_value=cv))  # fmt: skip
    res = simulate(ltf, Evaluation(ev.htf_trend, sig, ev.atr), cfg)
    a = stats(res.trades, res.start_equity)
    mid = (found[0]["time"] + found[-1]["time"]) / 2 if found else 0
    h1 = stats([t for t in res.trades if t.entry_time < mid], cfg.equity)
    h2 = stats([t for t in res.trades if t.entry_time >= mid], cfg.equity)
    return {**a, "h1": h1["avg_r"], "h2": h2["avg_r"], "n1": h1["trades"], "n2": h2["trades"]}


def line(sym: str, label: str, a: dict[str, Any]) -> str:
    return (
        f"{sym:8s} {label:27s} n={a['trades']:3d} R/trade={a['avg_r']:+.2f}"
        f" total={a['avg_r'] * a['trades']:+6.1f}R win={a['win_rate']:5.1f}%"
        f" PF={a['profit_factor'] if a['profit_factor'] is not None else '-'}"
        f" dd={a['max_dd_pct']:5.2f}% halves {a['h1']:+.2f} ({a['n1']}) /"
        f" {a['h2']:+.2f} ({a['n2']})"
    )


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--symbols", default="BTCUSD,ETHUSD")
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--minutes", type=int, default=7)
    args = ap.parse_args(argv)
    pool = await connect_pool(get_settings().postgres_dsn, max_size=2)
    since = time.time() - args.days * 86400
    start = datetime.fromtimestamp(since - WARMUP_DAYS * 86400, UTC)
    rc = 0
    try:
        for sym in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
            one = await load_1m(pool, sym, start, mark=await has_mark(pool, sym))
            cv = float(
                await pool.fetchval("SELECT contract_value FROM products WHERE symbol = $1", sym)
                or 0.001
            )
            days = (one[-1].time - one[0].time) / 86400 if one else 0
            print(f"{sym}: {len(one)} 1m candles ({days:.0f} days incl. {WARMUP_DAYS} warm-up,"
                  f" {sum(1 for b in one if b.volume)} with volume)")  # fmt: skip
            if days < WARMUP_DAYS + 7:
                print(f"{sym}: not enough 1m history (run the backfill first)")
                rc = 1
                continue
            t0 = time.monotonic()
            ltf, ev, found = ideas(one, args.minutes, since)
            longs = sum(1 for x in found if x["side"] == "buy")
            print(f"{sym}: {len(found)} POC retest ideas ({longs} long,"
                  f" {len(found) - longs} short) in {time.monotonic() - t0:.0f}s")  # fmt: skip
            for label, rr, be in VARIANTS:
                print(line(sym, label, run(ltf, ev, found, rr, be, cv)))
    finally:
        await pool.close()
    return rc


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
