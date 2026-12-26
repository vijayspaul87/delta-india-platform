# ruff: noqa: E501  (the form table reads best one field per line)
"""Known strategies: the settings each one takes (shown as a form on the Strategies page)
and validation of what is saved. The form is defined here, next to the code that uses the
values, so the UI never drifts from the strategy."""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

from engine.strategies.mtf import MtfParams

Field = dict[str, Any]


def _f(key: str, label: str, kind: str, group: str, **kw: Any) -> Field:
    return {"key": key, "label": label, "kind": kind, "group": group, **kw}


MTF_FIELDS: list[Field] = [
    # -- the settings most people change --------------------------------------------------
    _f("symbol", "Symbol", "select", "Market & size", options=[],
       help="What it trades. Delta keeps one net position per symbol: don't share it with TradingView alerts."),
    _f("risk_pct", "Risk per trade (% of equity)", "float", "Market & size", min=0.05, max=2, step=0.05,
       help="Live size: if the stop is hit you lose this % of your equity (that loss is 1R). 0.5 % is a sound start. Paper uses PAPER_CONTRACTS."),
    _f("max_contracts", "Max contracts per order", "int", "Market & size", min=1, max=10_000, step=1,
       help="A cap on the size the risk % gives (1000 contracts = 1 BTC)."),
    _f("htf_minutes", "Trend timeframe", "select", "Timeframes", options=[60, 240],
       labels={"60": "1h", "240": "4h"}, help="The chart that decides the direction: longs only in an up-trend, shorts only in a down-trend. Tested: 4h works, 1h does not."),
    _f("ltf_minutes", "Entry timeframe", "select", "Timeframes", options=[3, 5, 7, 15, 20, 30, 60],
       labels={"3": "3m", "5": "5m", "7": "7m", "15": "15m", "20": "20m", "30": "30m", "60": "1h"},
       help="The candles that time the entry. Every closed candle of this size is checked for a setup."),
    _f("setups", "Setups", "multi", "Setups", options=["pullback", "ob_retest", "reversal", "bos_retest"],
       labels={"pullback": "Pullback in trend", "ob_retest": "Order-block zone retest",
               "reversal": "Reversal on confirmation", "bos_retest": "Break of structure + retest"},
       help="Which entry patterns it trades. OB zones uses only the order-block retest."),
    _f("value_area_days", "Value area filter (days, 0 = off)", "int", "Setups", min=0, max=10, step=1,
       help="Trade only when the entry is inside the range where BTC spent 70 % of its time over the last N days (its 'fair value'). Zones outside it are old one-off spikes that tend to fail. Backtest: better on all three strategies."),
    _f("zone_minutes", "Zones from timeframe", "select", "Setups", options=[0, 15, 30, 60],
       labels={"0": "Entry timeframe", "15": "15m", "30": "30m", "60": "1h"},
       help="Order-block zones are drawn on this chart; entries still come from the entry timeframe."),
    _f("entry_mode", "Entry order", "select", "Entries & exits", options=["limit", "market"],
       labels={"limit": "Limit at signal price (maker)", "market": "Market (taker)"},
       help="Limit: cheaper fees, may not fill. Market: always fills, higher fee."),
    _f("limit_bars", "Limit order valid (bars)", "int", "Entries & exits", min=1, max=50, step=1,
       help="How many entry candles a limit order waits before it is cancelled."),
    _f("trail_atr", "Trailing stop (ATR, 0 = off)", "float", "Entries & exits", min=0, max=50, step=0.5,
       help="Once in profit the stop follows the best price this many ATRs behind (ATR = average candle size). Needs the Risk page trailing switch on."),
    _f("trail_after_r", "Start trailing after (R)", "float", "Entries & exits", min=0, max=10, step=0.1,
       help="R = what the trade risks. 1 = start trailing once it has made as much as it risked."),
    _f("rr", "Fixed target (R, 0 = none)", "float", "Entries & exits", min=0, max=20, step=0.5,
       help="Take profit at this many R (2 = a 1:2 trade). 0 = no target: the trailing stop decides the exit."),
    _f("breakeven_r", "Stop to break-even after (R, 0 = off)", "float", "Entries & exits", min=0, max=10, step=0.1,
       help="Move the stop to the entry price once the trade has made this many R: fewer losses, smaller wins."),
    _f("exit_on_htf_flip", "Exit when the trend turns", "bool", "Entries & exits",
       help="Close the trade when the trend timeframe turns against it."),
    # -- advanced: tuned in the backtests, change only to experiment ---------------------
    _f("htf_mode", "Trend from", "select", "Trend filter", options=["ema", "bayes", "both"],
       labels={"ema": "EMA cross", "bayes": "Bayesian indicator", "both": "both agree"}, advanced=True,
       help="How the trend is read: EMA fast above slow = up."),
    _f("htf_ema_fast", "Trend EMA fast", "int", "Trend filter", min=2, max=500, step=1, advanced=True,
       help="Fast moving average of the trend chart (50 tested)."),
    _f("htf_ema_slow", "Trend EMA slow", "int", "Trend filter", min=3, max=1000, step=1, advanced=True,
       help="Slow moving average of the trend chart (200 tested)."),
    _f("htf_bayes_length", "Bayesian MA length", "int", "Trend filter", min=10, max=2000, step=1, advanced=True),
    _f("htf_bayes_gap_length", "Bayesian fast/slow gap", "int", "Trend filter", min=0, max=2000, step=1, advanced=True),
    _f("htf_bayes_gap", "Bayesian gradient gap", "int", "Trend filter", min=10, max=2000, step=1, advanced=True),
    _f("htf_margin", "Bayesian margin around 0.5", "float", "Trend filter", min=0, max=0.3, step=0.01, advanced=True),
    _f("trend_source", "Trend read from", "select", "Trend filter", options=["htf", "ltf_bayes"],
       labels={"htf": "Trend timeframe (above)", "ltf_bayes": "Bayesian indicator on the entry timeframe"}, advanced=True),
    _f("ob_len", "Order-block swing look-back", "int", "Setups", min=3, max=200, step=1, advanced=True,
       help="Candles each side that make a swing for an order block (14, as in your indicator)."),
    _f("ob_max_age_bars", "Ignore zones older than (bars)", "int", "Setups", min=10, max=5000, step=10, advanced=True),
    _f("zone_atr", "Stops and trail sized by the zone timeframe's ATR", "bool", "Setups", advanced=True,
       help="Measure the ATR on the zone chart (calmer, wider) instead of the entry chart."),
    _f("strong_close", "Strong rejection close (top / bottom 40 % of the candle)", "bool", "Setups", advanced=True,
       help="Enter only when the candle closes firmly away from the zone."),
    _f("ltf_ema_fast", "Entry EMA fast", "int", "Setups", min=2, max=500, step=1, advanced=True),
    _f("ltf_ema_slow", "Entry EMA slow", "int", "Setups", min=3, max=1000, step=1, advanced=True),
    _f("pullback_lookback", "Pullback look-back (bars)", "int", "Setups", min=1, max=200, step=1, advanced=True),
    _f("reversal_hours", "Reversal: hours after a trend flip", "int", "Setups", min=1, max=48, step=1, advanced=True),
    _f("retest_bars", "Retest: bars after the break", "int", "Setups", min=1, max=500, step=1, advanced=True),
    _f("swing_k", "Swing strength (bars each side)", "int", "Setups", min=1, max=20, step=1, advanced=True),
    _f("min_stop_pct", "Minimum stop (% of price)", "float", "Entries & exits", min=0.05, max=5, step=0.05, advanced=True,
       help="Stops closer than this are widened, so fees stay a small part of 1R."),
    _f("stop_atr", "Stop buffer (ATR)", "float", "Entries & exits", min=0, max=5, step=0.05, advanced=True,
       help="Extra room beyond the zone for the stop."),
    _f("max_stop_atr", "Skip if stop wider than (ATR)", "float", "Entries & exits", min=0.5, max=50, step=0.5, advanced=True),
]  # fmt: skip

# The owner's indicator as a strategy: trend from the Bayesian indicator on 15m, trade the
# retest of its newest order-block band (research: docs/strategies/mtf_trend.md).
OB_BANDS_DEFAULTS = MtfParams(
    symbol="BTCUSD",
    ltf_minutes=15,
    setups=["ob_retest"],
    # tuning 2026-12-15 (docs/strategies/tuning_2026-12.md): the trend from the 4h EMA instead of
    # the Bayesian indicator, a strong close, trail 10: +1.12R vs +0.37R per trade
    trend_source="htf",
    strong_close=True,
    trail_atr=10.0,
    breakeven_r=2.0,  # stop to entry at +2R (docs/strategies/tuning_2026-12.md)
    value_area_days=3,  # value-area filter (+1.62R vs +1.14R per trade)
)

# Pullback in the 4h trend (mtf_trend), tuning 2026-12-15: 30m entries and trail 10
# (+1.11R vs +0.23R per trade on 7m with trail 6).
MTF_TREND_DEFAULTS = MtfParams(
    symbol="BTCUSD", ltf_minutes=30, trail_atr=10.0, breakeven_r=2.0, value_area_days=3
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
    breakeven_r=2.0,  # stop to entry at +2R: +1.27R vs +1.19R, 46 % vs 27 % wins, DD 6.7 vs 8.6 %
    value_area_days=3,  # value-area filter: +2.14R vs +1.27R per trade, DD 4.2 vs 6.7 %
)

# OB zones with a fixed target (owner's comparison copy, 2026-12-15): the same entries, a 1:4
# take-profit instead of the trailing stop. Backtest: +0.60R per trade vs +2.14R trailing.
OB_ZONES_TP_DEFAULTS = replace(OB_ZONES_7M_DEFAULTS, rr=4.0, trail_atr=0.0, breakeven_r=0.0)

# How each strategy is called on cards and in Mattermost (the bot's own setups: "pullback")
STRATEGY_NAMES = {
    "autopilot": "Autopilot (paper: BTC, gold)",
    "pullback": "Pullback setups (3m EMA)",
    "ob_bands": "OB bands (vj_bayes_ob)",
    "mtf_trend": "MTF trend",
    "ob_zones_7m": "OB zones (3m, trailing)",
    "ob_zones_tp": "OB zones (3m, fixed 1:4 target)",
    "confluence": "Confluence (30m, 2R)",
    "confluence_strong": "Confluence STRONG (2R)",
    "confluence_wide": "Confluence with room (4x stop, trailing)",
    "frvp_poc": "FRVP POC retest (2R)",
    "missed_near": "Missed: near miss (2R)",
    "missed_reversal": "Missed: trend reversal (2R)",
    "missed_retest": "Missed: retest (2R)",
    "missed_failed": "Missed: false break (2R)",
    "smc_15m": "Smart money 15m (2R)",
    "smc_60m": "Smart money 1h (2R)",
    "smc_240m": "Smart money 4h (2R)",
    "smc_60m_trend": "Smart money 1h with the 4h trend (2R)",
    "club_pullback": "Club: confluence after a deep pullback (2R)",
    "conviction": "STRONG alerts (2R)",
}

# The idea alerts traded in paper, one strategy per type (engine/agents/setups): status ->
# strategy. OB ideas are the OB zones strategies' own; zone breaks have no entry (their
# retest is traded).
IDEA_STRATEGIES = {
    "confluence": "confluence",
    "frvp": "frvp_poc",
    "filtered": "missed_near",
    "reversal": "missed_reversal",
    "retest": "missed_retest",
    "failed": "missed_failed",
}


# Smart money signals paper-traded live (engine/agents/setups): candle minutes -> strategy
SMC_STRATEGIES = {15: "smc_15m", 60: "smc_60m"}

# The clubbed strategy (engine/analysis/club.py): a confluence idea with the 4h trend after the
# 4h structure broke against it; paper-traded beside its parent
CLUB_STRATEGY = "club_pullback"

# The confluence idea with a four times wider stop and a trail (engine/analysis/widestop.py)
WIDE_STRATEGY = "confluence_wide"

# The bots under test (owner, 2026-12-26: few things, tested well), and the ones stopped then: they lost
# or did not hold on 2020-23 and 2025-26 (migration 0078). The app folds stopped ones away.
KEPT = ("confluence_wide", "ob_zones_7m", "ob_bands")
STOPPED = (
    "mtf_trend", "ob_zones_tp", "confluence", "confluence_strong", "club_pullback", "missed_near",
    "missed_reversal", "missed_retest", "missed_failed", "frvp_poc", "smc_15m", "smc_60m",
    "autopilot", "pullback",
)  # fmt: skip

# STRONG conviction alerts paper-traded with their own record (engine/analysis/conviction.py)
CONVICTION_STRATEGY = "conviction"


# Claude's own strategies from the idea desk (engine/analysis/ideadesk.py): ai_idea_<number>
AI_IDEA = "ai_idea_"


def strategy_name(name: str | None) -> str:
    if name and name.startswith(AI_IDEA):
        return f"Claude's idea #{name.removeprefix(AI_IDEA)}"
    return STRATEGY_NAMES.get(name or "pullback", name or "pullback")


SCHEMAS: dict[str, tuple[list[Field], dict[str, Any]]] = {
    "mtf_trend": (MTF_FIELDS, asdict(MTF_TREND_DEFAULTS)),
    "ob_bands": (MTF_FIELDS, asdict(OB_BANDS_DEFAULTS)),
    "ob_zones_7m": (MTF_FIELDS, asdict(OB_ZONES_7M_DEFAULTS)),
    "ob_zones_tp": (MTF_FIELDS, asdict(OB_ZONES_TP_DEFAULTS)),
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
