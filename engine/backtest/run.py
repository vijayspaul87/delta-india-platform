"""One backtest run, shared by the command line script and the API (Strategies page)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from engine.backtest.report import report
from engine.backtest.sim import Costs, SimConfig, sim_config, simulate
from engine.strategies.mtf import MtfParams, evaluate
from engine.strategies.ta import Bar, resample

MAX_TRADES_RETURNED = 2000


def warmup_minutes(p: MtfParams) -> int:
    """History the indicators need before signals are reliable (4h EMA 200, or the
    Bayesian indicator's ~1500 bars on the entry timeframe)."""
    need = 0
    if p.trend_source == "htf":  # the trend timeframe's EMAs (and Bayesian, if used)
        need = p.htf_minutes * p.htf_ema_slow
        if p.htf_mode in ("bayes", "both"):
            need = max(need, p.htf_minutes * (3 * p.htf_bayes_length + p.htf_bayes_gap))
    if p.trend_source == "ltf_bayes" or "ob_retest" in p.setups:
        # the indicator on the entry timeframe, or on the zone timeframe when zones come from it
        need = max(need, (p.zone_minutes or p.ltf_minutes) * 1510)
    return need


def run_backtest(
    one_min: list[Bar],
    params: MtfParams,
    *,
    risk_pct: float = 1.0,
    split: float = 1 / 3,
    contract_value: float = 0.001,
) -> dict[str, Any]:
    """Backtest `params` on 1m candles (oldest first). Returns the report plus the equity
    curve and the trades, ready to show."""
    ltf = resample(one_min, params.ltf_minutes)
    htf = resample(one_min, params.htf_minutes)
    if ltf and one_min and ltf[-1].time + params.ltf_minutes * 60 > one_min[-1].time + 60:
        ltf = ltf[:-1]  # drop the unfinished last bar
    cfg: SimConfig = sim_config(
        params, risk_pct=risk_pct, costs=Costs(contract_value=contract_value)
    )
    zone = resample(one_min, params.zone_minutes) if params.zone_minutes else None
    ev = evaluate(ltf, htf, params, zone)
    res = simulate(ltf, ev, cfg)
    split_time = ltf[int(len(ltf) * (1 - split))].time if ltf else None
    out = report(res, split_time)
    span_min = (one_min[-1].time - one_min[0].time) // 60 if one_min else 0
    out["config"] = {
        "params": asdict(params),
        "risk_pct": risk_pct,
        "bars": len(ltf),
        "from": one_min[0].time if one_min else None,
        "to": one_min[-1].time if one_min else None,
        "split_time": split_time,
        "warmup_minutes": warmup_minutes(params),
        "short_history": span_min < 2 * warmup_minutes(params),
    }
    out["equity"] = [[t, round(e, 2)] for t, e in res.equity_curve]
    out["trades"] = [
        {
            "setup": t.setup,
            "side": t.side,
            "entry_time": t.entry_time,
            "exit_time": t.exit_time,
            "entry": round(t.entry, 4),
            "exit": round(t.exit, 4),
            "stop": round(t.stop, 4),
            "contracts": t.contracts,
            "reason": t.reason,
            "pnl": round(t.pnl, 2),
            "r": round(t.r, 3),
            "fees": round(t.fees, 2),
        }
        for t in res.trades[-MAX_TRADES_RETURNED:]
    ]
    return out
