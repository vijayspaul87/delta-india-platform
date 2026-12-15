# ruff: noqa: E501  (the form table reads best one field per line)
"""Known strategies: the settings each one takes (shown as a form on the Strategies page)
and validation of what is saved. The form is defined here, next to the code that uses the
values, so the UI never drifts from the strategy."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from engine.strategies.mtf import MtfParams

Field = dict[str, Any]


def _f(key: str, label: str, kind: str, group: str, **kw: Any) -> Field:
    return {"key": key, "label": label, "kind": kind, "group": group, **kw}


MTF_FIELDS: list[Field] = [
    _f("symbol", "Symbol", "select", "Market & size", options=[],
       help="Delta keeps one net position per symbol: don't share it with TradingView alerts."),
    _f("risk_pct", "Risk per trade (% of equity)", "float", "Market & size", min=0.05, max=2, step=0.05),
    _f("max_contracts", "Max contracts per order", "int", "Market & size", min=1, max=10_000, step=1),
    _f("htf_minutes", "Trend timeframe", "select", "Timeframes", options=[60, 240],
       labels={"60": "1h", "240": "4h"}, help="Backtest: 1h trend had no edge; 4h did."),
    _f("ltf_minutes", "Entry timeframe", "select", "Timeframes", options=[3, 5, 7, 15, 20, 30, 60],
       labels={"3": "3m", "5": "5m", "7": "7m", "15": "15m", "20": "20m", "30": "30m", "60": "1h"},
       help="Trend zones (docs/strategies/trend_zones.md): 30m zones with the 4h EMA trend."),
    _f("htf_mode", "Trend from", "select", "Trend filter", options=["ema", "bayes", "both"],
       labels={"ema": "EMA cross", "bayes": "Bayesian indicator", "both": "both agree"}),
    _f("htf_ema_fast", "Trend EMA fast", "int", "Trend filter", min=2, max=500, step=1),
    _f("htf_ema_slow", "Trend EMA slow", "int", "Trend filter", min=3, max=1000, step=1),
    _f("htf_bayes_length", "Bayesian MA length", "int", "Trend filter", min=10, max=2000, step=1),
    _f("htf_bayes_gap_length", "Bayesian fast/slow gap", "int", "Trend filter", min=0, max=2000, step=1),
    _f("htf_bayes_gap", "Bayesian gradient gap", "int", "Trend filter", min=10, max=2000, step=1),
    _f("htf_margin", "Bayesian margin around 0.5", "float", "Trend filter", min=0, max=0.3, step=0.01),
    _f("trend_source", "Trend read from", "select", "Trend filter", options=["htf", "ltf_bayes"],
       labels={"htf": "Trend timeframe (above)", "ltf_bayes": "Bayesian indicator on the entry timeframe"}),
    _f("setups", "Setups", "multi", "Setups", options=["pullback", "ob_retest", "reversal", "bos_retest"],
       labels={"pullback": "Pullback in trend", "ob_retest": "Order-block band retest",
               "reversal": "Reversal on confirmation", "bos_retest": "Break of structure + retest"}),
    _f("ob_len", "Order-block swing look-back", "int", "Setups", min=3, max=200, step=1),
    _f("ob_max_age_bars", "Ignore bands older than (bars)", "int", "Setups", min=10, max=5000, step=10),
    _f("zone_minutes", "Zones from timeframe", "select", "Setups", options=[0, 15, 30, 60],
       labels={"0": "Entry timeframe", "15": "15m", "30": "30m", "60": "1h"},
       help="Order-block zones from a higher timeframe, entries on the entry timeframe."),
    _f("zone_atr", "Stops and trail sized by the zone timeframe's ATR", "bool", "Setups"),
    _f("strong_close", "Strong rejection close (top / bottom 40 % of the candle)", "bool", "Setups"),
    _f("ltf_ema_fast", "Entry EMA fast", "int", "Setups", min=2, max=500, step=1),
    _f("ltf_ema_slow", "Entry EMA slow", "int", "Setups", min=3, max=1000, step=1),
    _f("pullback_lookback", "Pullback look-back (bars)", "int", "Setups", min=1, max=200, step=1),
    _f("reversal_hours", "Reversal: hours after a trend flip", "int", "Setups", min=1, max=48, step=1),
    _f("retest_bars", "Retest: bars after the break", "int", "Setups", min=1, max=500, step=1),
    _f("swing_k", "Swing strength (bars each side)", "int", "Setups", min=1, max=20, step=1),
    _f("entry_mode", "Entry order", "select", "Entries & exits", options=["limit", "market"],
       labels={"limit": "Limit at signal price (maker)", "market": "Market (taker)"}),
    _f("limit_bars", "Limit order valid (bars)", "int", "Entries & exits", min=1, max=50, step=1),
    _f("min_stop_pct", "Minimum stop (% of price)", "float", "Entries & exits", min=0.05, max=5, step=0.05),
    _f("stop_atr", "Stop buffer (ATR)", "float", "Entries & exits", min=0, max=5, step=0.05),
    _f("max_stop_atr", "Skip if stop wider than (ATR)", "float", "Entries & exits", min=0.5, max=50, step=0.5),
    _f("trail_atr", "Trailing stop (ATR, 0 = off)", "float", "Entries & exits", min=0, max=50, step=0.5),
    _f("trail_after_r", "Start trailing after (R)", "float", "Entries & exits", min=0, max=10, step=0.1),
    _f("rr", "Fixed target (R, 0 = none)", "float", "Entries & exits", min=0, max=20, step=0.5),
    _f("breakeven_r", "Stop to break-even after (R, 0 = off)", "float", "Entries & exits", min=0, max=10, step=0.1),
    _f("exit_on_htf_flip", "Exit when the trend turns", "bool", "Entries & exits"),
]  # fmt: skip

# The owner's indicator as a strategy: trend from the Bayesian indicator on 15m, trade the
# retest of its newest order-block band (research: docs/strategies/mtf_trend.md).
OB_BANDS_DEFAULTS = MtfParams(
    symbol="BTCUSD", ltf_minutes=15, trend_source="ltf_bayes", setups=["ob_retest"]
)

# OB zones, 7m entries (docs/strategies/ob_zones_7m.md): 30m order-block zones, entries on 7m
# candles in the 4h EMA trend, a strong rejection close, stops and a wide trail by the 30m ATR.
OB_ZONES_7M_DEFAULTS = MtfParams(
    symbol="BTCUSD",
    ltf_minutes=3,  # 3m entries (was 7m; the name stays for continuity)
    htf_minutes=240,
    htf_mode="ema",
    trend_source="htf",
    setups=["ob_retest"],
    zone_minutes=30,
    zone_atr=True,
    strong_close=True,
    trail_atr=10.0,  # trail sweep (docs/strategies/ob_zones_7m.md): 10 beat 8 and held up lately
)

SCHEMAS: dict[str, tuple[list[Field], dict[str, Any]]] = {
    "mtf_trend": (MTF_FIELDS, asdict(MtfParams(symbol="BTCUSD"))),  # BTC only (TRADE_SYMBOLS)
    "ob_bands": (MTF_FIELDS, asdict(OB_BANDS_DEFAULTS)),
    "ob_zones_7m": (MTF_FIELDS, asdict(OB_ZONES_7M_DEFAULTS)),
}


def schema(name: str, symbols: list[str]) -> dict[str, Any] | None:
    """Form fields (symbol options filled in) and defaults for a strategy, if it has one."""
    entry = SCHEMAS.get(name)
    if entry is None:
        return None
    fields, defaults = entry
    out = []
    for f in fields:
        g = dict(f)
        if g["key"] == "symbol":
            g["options"] = sorted(set(symbols) or {defaults["symbol"]})
        out.append(g)
    return {"fields": out, "defaults": defaults}


class InvalidParams(ValueError):
    pass


def validate(name: str, params: dict[str, Any], symbols: list[str]) -> dict[str, Any]:
    """Check saved settings against the strategy's form. Strategies without a form (e.g. the
    chart indicator, validated by the chart) are passed through."""
    sch = schema(name, symbols)
    if sch is None:
        return params
    fields = {f["key"]: f for f in sch["fields"]}
    out: dict[str, Any] = {}
    for k, v in params.items():
        f = fields.get(k)
        if f is None:
            raise InvalidParams(f"unknown setting {k}")
        kind = f["kind"]
        if kind == "bool":
            if not isinstance(v, bool):
                raise InvalidParams(f"{k}: true or false")
        elif kind in ("int", "float"):
            if isinstance(v, bool) or not isinstance(v, int | float):
                raise InvalidParams(f"{k}: a number")
            if kind == "int" and v != int(v):
                raise InvalidParams(f"{k}: a whole number")
            if not f["min"] <= v <= f["max"]:
                raise InvalidParams(f"{k}: between {f['min']} and {f['max']}")
            v = int(v) if kind == "int" else float(v)
        elif kind == "select":
            if v not in f["options"]:
                raise InvalidParams(f"{k}: one of {f['options']}")
        elif kind == "multi":
            if not isinstance(v, list) or not v or any(x not in f["options"] for x in v):
                raise InvalidParams(f"{k}: one or more of {f['options']}")
            v = [x for x in f["options"] if x in v]
        out[k] = v
    merged = {**sch["defaults"], **out}
    if merged["htf_ema_fast"] >= merged["htf_ema_slow"]:
        raise InvalidParams("trend EMA fast must be shorter than slow")
    if merged["ltf_ema_fast"] >= merged["ltf_ema_slow"]:
        raise InvalidParams("entry EMA fast must be shorter than slow")
    return out
