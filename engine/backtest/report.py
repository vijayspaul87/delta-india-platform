"""Backtest statistics: overall, per setup and side, and per month."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from engine.backtest.sim import SimResult, Trade


def stats(trades: Iterable[Trade], start_equity: float) -> dict[str, Any]:
    ts = list(trades)
    n = len(ts)
    wins = [t for t in ts if t.pnl > 0]
    gross_win = sum(t.pnl for t in wins)
    gross_loss = -sum(t.pnl for t in ts if t.pnl <= 0)
    eq = peak = start_equity
    max_dd = 0.0
    for t in sorted(ts, key=lambda x: x.exit_time):
        eq += t.pnl
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak if peak else 0.0)
    pnl = sum(t.pnl for t in ts)
    return {
        "trades": n,
        "win_rate": round(len(wins) / n * 100, 1) if n else 0.0,
        "avg_r": round(sum(t.r for t in ts) / n, 3) if n else 0.0,
        "avg_r_gross": round(sum(t.r_gross for t in ts) / n, 3) if n else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "pnl": round(pnl, 2),
        "return_pct": round(pnl / start_equity * 100, 2),
        "max_dd_pct": round(max_dd * 100, 2),
        "fees": round(sum(t.fees for t in ts), 2),
        "avg_hold_bars": round(sum(t.exit_bar - t.entry_bar for t in ts) / n, 1) if n else 0.0,
    }


def report(res: SimResult, split_time: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"all": stats(res.trades, res.start_equity)}
    by: dict[str, list[Trade]] = defaultdict(list)
    for t in res.trades:
        by[t.setup].append(t)
        by[f"{t.setup}:{'long' if t.side == 1 else 'short'}"].append(t)
    out["by_setup"] = {k: stats(v, res.start_equity) for k, v in sorted(by.items())}
    exits: dict[str, int] = defaultdict(int)
    for t in res.trades:
        exits[t.reason] += 1
    out["exits"] = dict(exits)
    months: dict[str, list[Trade]] = defaultdict(list)
    for t in res.trades:
        months[time.strftime("%Y-%m", time.gmtime(t.entry_time))].append(t)
    out["by_month"] = {k: stats(v, res.start_equity) for k, v in sorted(months.items())}
    if split_time is not None:
        out["in_sample"] = stats(
            [t for t in res.trades if t.entry_time < split_time], res.start_equity
        )
        out["out_of_sample"] = stats(
            [t for t in res.trades if t.entry_time >= split_time], res.start_equity
        )
    return out
