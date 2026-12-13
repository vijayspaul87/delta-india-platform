"""The owner's TradingView indicator "VJ_Bayesian + OB TP (Filtered, ADX fallback)" in Python.

Bar-for-bar the same as the web chart's port (web/src/indicator/bayes.ts); a shared fixture
test keeps the two in step. Credits and licences of the original: Bayesian trend core
© ChartPrime (Mozilla Public License 2.0); order-block logic adapted from LuxAlgo
(CC BY-NC-SA 4.0: non-commercial, share-alike). For the owner's private use under those terms.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, fields
from typing import Any

from engine.strategies.ta import (
    NA,
    Bar,
    Series,
    at,
    barssince,
    change,
    crossover,
    crossunder,
    ema,
    highest,
    isna,
    lowest,
    nz,
    rma,
    sma,
    true_range,
    vwma,
)


@dataclass
class BayesSettings:
    length: int = 400
    gap_length: int = 400
    gap: int = 300
    bayes_thr: float = 0.5
    use_hysteresis: bool = True
    hyst_margin: float = 0.03
    confirm_bars: int = 2
    use_trend_stack: bool = True
    use_slope_gate: bool = True
    slope_len: int = 5
    use_adx_gate: bool = True
    adx_len: int = 14
    adx_min: float = 18.0
    use_atr_gate: bool = True
    atr_len: int = 14
    atr_pct_min: float = 0.15
    cooldown_bars: int = 5
    one_way_lock: bool = False
    ob_len: int = 14
    ob_lookback: int = 2
    ob_use_body: bool = False
    stall_bars: int = 3
    min_stall_gap: int = 12
    marker_mode: str = "Important only"

    @classmethod
    def from_params(cls, params: dict[str, Any] | None) -> BayesSettings:
        """Known keys with the right type; everything else keeps its default."""
        s = cls()
        for f in fields(cls):
            v = (params or {}).get(f.name)
            default = getattr(s, f.name)
            if isinstance(default, bool):
                if isinstance(v, bool):
                    setattr(s, f.name, v)
            elif isinstance(default, int):
                if isinstance(v, int | float) and not isinstance(v, bool):
                    setattr(s, f.name, round(v))
            elif isinstance(default, float):
                if isinstance(v, int | float) and not isinstance(v, bool):
                    setattr(s, f.name, float(v))
            elif isinstance(v, str):
                setattr(s, f.name, v)
        return s


def warmup_bars(s: BayesSettings) -> int:
    return 3 * s.length + s.gap + 10


@dataclass
class OrderBlock:
    side: str  # bull | bear
    top: float
    btm: float
    loc: int
    breaker: bool = False


@dataclass
class BayesResult:
    posterior: Series
    raw_long: list[bool]
    raw_short: list[bool]
    long_entry: list[bool]
    short_entry: list[bool]
    tp_long: list[bool]
    tp_short: list[bool]
    zones: list[OrderBlock] = field(default_factory=list)
    slow: list[Series] = field(default_factory=list)  # sma, ema, dema, vwma trends
    fast: list[Series] = field(default_factory=list)
    # per bar: the newest order block of each side that is not broken yet (or None)
    demand: list[OrderBlock | None] = field(default_factory=list)
    supply: list[OrderBlock | None] = field(default_factory=list)


def _sig(source: Series, src: Series, g: int) -> Series:
    raw: Series = []
    for i, s in enumerate(source):
        v = 0.0
        for k in range(10):
            if s >= at(src, i, g - k):
                v = 1 - k / 10
                break
        raw.append(v)
    return ema(raw, 4)


def _adx(high: Series, low: Series, close: Series, n: int) -> Series:
    tr = rma(true_range(high, low, close), n)
    up = change(high)
    dn = [-v for v in change(low)]
    plus = [0.0 if isna(u) or u <= 0 or u <= d else u for u, d in zip(up, dn, strict=True)]
    minus = [0.0 if isna(d) or d <= 0 or d <= u else d for u, d in zip(up, dn, strict=True)]
    pr = rma(plus, n)
    mr = rma(minus, n)
    dx: Series = []
    for p_, m_, t in zip(pr, mr, tr, strict=True):
        p = 100 * p_ / t if t else NA
        m = 100 * m_ / t if t else NA
        dx.append(NA if isna(p) or isna(m) else 100 * abs(p - m) / max(p + m, 1e-10))
    return rma(dx, n)


MAX_OBS = 500
DEBUG_MODE = "Debug \u2013 inside any OB"  # same text as the TradingView input option


def compute_bayes(bars: Sequence[Bar], s: BayesSettings) -> BayesResult:
    n_bars = len(bars)
    open_ = [b.open for b in bars]
    high = [b.high for b in bars]
    low = [b.low for b in bars]
    close = [b.close for b in bars]
    vol = [b.volume for b in bars]
    source = [(b.high + b.low + b.close) / 3 for b in bars]

    L = s.length
    ema_s = ema(source, L)
    ema_ss = ema(ema_s, L)
    dema_s = ema([2 * a - b for a, b in zip(ema_s, ema_ss, strict=True)], L)
    sma_s = sma(source, L)
    vwma_s = vwma(source, vol, L)
    lf = max(1, L - s.gap_length)
    ema_f = ema(source, lf)
    ema_ff = ema(ema_f, lf)
    dema_f = ema([2 * a - b for a, b in zip(ema_f, ema_ff, strict=True)], lf)
    sma_f = sma(source, lf)
    vwma_f = vwma(source, vol, lf)

    fast = [_sig(source, x, s.gap) for x in (ema_f, sma_f, dema_f, vwma_f)]
    slow = [_sig(source, x, s.gap) for x in (ema_s, sma_s, dema_s, vwma_s)]
    posterior: Series = []
    for i in range(n_bars):
        pu = sum(x[i] for x in slow) / 4
        lu = sum(x[i] for x in fast) / 4
        den = pu * lu + (1 - pu) * (1 - lu)
        p = pu * lu / den if den else NA
        posterior.append(0.0 if isna(p) else p)

    e20 = ema(close, 20)
    e74 = ema(close, 74)
    e150 = ema(close, 150)
    adxv = _adx(high, low, close, s.adx_len)
    atrv = rma(true_range(high, low, close), s.atr_len)
    upper = s.bayes_thr + (s.hyst_margin if s.use_hysteresis else 0)
    lower = s.bayes_thr - (s.hyst_margin if s.use_hysteresis else 0)
    since_not_above = barssince([p <= upper for p in posterior])
    since_not_below = barssince([p >= lower for p in posterior])

    max_ob = [max(b.close, b.open) if s.ob_use_body else b.high for b in bars]
    min_ob = [min(b.close, b.open) if s.ob_use_body else b.low for b in bars]
    hi = highest(high, s.ob_len)
    lo = lowest(low, s.ob_len)
    os_ = 0
    prev_os: float = NA
    topy = topx = btmy = btmx = NA
    bull: list[OrderBlock] = []
    bear: list[OrderBlock] = []

    raw_long = [False] * n_bars
    raw_short = [False] * n_bars
    long_entry = [False] * n_bars
    short_entry = [False] * n_bars
    tp_long = [False] * n_bars
    tp_short = [False] * n_bars
    last_signal: float = NA
    dir_lock = 0
    pos_state = 0
    prev_long_expr = prev_short_expr = False
    prev_long_hold = prev_short_hold = False
    stall_long = stall_short = 0
    last_stall: float = NA
    demand: list[OrderBlock | None] = []
    supply: list[OrderBlock | None] = []

    for i in range(n_bars):
        p = posterior[i]
        raw_long[i] = crossover(posterior, s.bayes_thr, i)
        raw_short[i] = crossunder(posterior, s.bayes_thr, i)
        c = close[i]
        stack_long = e20[i] > e74[i] and e74[i] > e150[i] and c > e20[i]
        stack_short = e20[i] < e74[i] and e74[i] < e150[i] and c < e20[i]
        slope = e74[i] - at(e74, i, s.slope_len)
        adx_ok = adxv[i] >= s.adx_min
        atr_ok = (atrv[i] / c) * 100 >= s.atr_pct_min if c else False
        long_hold = since_not_above[i] > s.confirm_bars - 1 if s.use_hysteresis else p > s.bayes_thr
        short_hold = (
            since_not_below[i] > s.confirm_bars - 1 if s.use_hysteresis else p < s.bayes_thr
        )
        cooldown_ok = isna(last_signal) or i - last_signal > s.cooldown_bars
        gates = (not s.use_adx_gate or adx_ok) and (not s.use_atr_gate or atr_ok) and cooldown_ok
        # entry trigger: with hysteresis the bar the hold is first confirmed (posterior beyond
        # the band for confirm_bars bars), else the raw cross (as the Pine script)
        long_trig = long_hold and not prev_long_hold if s.use_hysteresis else raw_long[i]
        short_trig = short_hold and not prev_short_hold if s.use_hysteresis else raw_short[i]
        prev_long_hold, prev_short_hold = long_hold, short_hold
        long_base = (
            long_trig
            and (not s.use_trend_stack or stack_long)
            and (not s.use_slope_gate or slope > 0)
            and gates
        )
        short_base = (
            short_trig
            and (not s.use_trend_stack or stack_short)
            and (not s.use_slope_gate or slope < 0)
            and gates
        )
        if long_base or short_base:
            last_signal = i
        neutral = crossover(posterior, 0.5, i) or crossunder(posterior, 0.5, i)
        if neutral:
            dir_lock = 0
        long_expr = long_base and (not s.one_way_lock or dir_lock <= 0)
        short_expr = short_base and (not s.one_way_lock or dir_lock >= 0)
        long_entry[i] = long_expr and not prev_long_expr
        short_entry[i] = short_expr and not prev_short_expr
        prev_long_expr, prev_short_expr = long_expr, short_expr
        if long_entry[i]:
            dir_lock = 1
            pos_state = 1
        if short_entry[i]:
            dir_lock = -1
            pos_state = -1
        if neutral:
            pos_state = 0
        if pos_state != 0:
            infer = pos_state
        elif p > s.bayes_thr + s.hyst_margin:
            infer = 1
        elif p < s.bayes_thr - s.hyst_margin:
            infer = -1
        else:
            infer = 0

        # swings
        h_back = at(high, i, s.ob_len)
        l_back = at(low, i, s.ob_len)
        os_ = 0 if h_back > hi[i] else 1 if l_back < lo[i] else os_
        if os_ == 0 and prev_os != 0:
            topy, topx = h_back, float(i - s.ob_len)
        if os_ == 1 and prev_os != 1:
            btmy, btmx = l_back, float(i - s.ob_len)
        prev_os = os_

        if c > nz(topy) and not isna(topy):
            minima, maxima = at(max_ob, i, 1), at(min_ob, i, 1)
            loc = bars[i - 1].time if i >= 1 else 0
            for k in range(1, int(i - nz(topx, i) - 1) + 1):
                minima = min(at(min_ob, i, k), minima)
                maxima = at(max_ob, i, k) if minima == at(min_ob, i, k) else maxima
                loc = bars[i - k].time if minima == at(min_ob, i, k) else loc
            bull.insert(0, OrderBlock("bull", maxima, minima, loc))
            del bull[MAX_OBS:]
        if c < nz(btmy) and not isna(btmy):
            minima, maxima = at(min_ob, i, 1), at(max_ob, i, 1)
            loc = bars[i - 1].time if i >= 1 else 0
            for k in range(1, int(i - nz(btmx, i) - 1) + 1):
                maxima = max(at(max_ob, i, k), maxima)
                minima = at(min_ob, i, k) if maxima == at(max_ob, i, k) else minima
                loc = bars[i - k].time if maxima == at(max_ob, i, k) else loc
            bear.insert(0, OrderBlock("bear", maxima, minima, loc))
            del bear[MAX_OBS:]

        for k in range(len(bull) - 1, -1, -1):
            e = bull[k]
            if not e.breaker:
                if min(c, open_[i]) < e.btm:
                    e.breaker = True
            elif c > e.top:
                del bull[k]
        for k in range(len(bear) - 1, -1, -1):
            e = bear[k]
            if not e.breaker:
                if max(c, open_[i]) > e.top:
                    e.breaker = True
            elif c < e.btm:
                del bear[k]

        demand.append(
            next((OrderBlock(e.side, e.top, e.btm, e.loc) for e in bull if not e.breaker), None)
        )
        supply.append(
            next((OrderBlock(e.side, e.top, e.btm, e.loc) for e in bear if not e.breaker), None)
        )
        bt, bb = (bear[0].top, bear[0].btm) if bear else (NA, NA)
        ut, ub = (bull[0].top, bull[0].btm) if bull else (NA, NA)
        debug = s.marker_mode == DEBUG_MODE
        important = s.marker_mode == "Important only"
        allow_long = debug or (important and infer == 1)
        allow_short = debug or (important and infer == -1)

        def inside(top: float, btm: float, c: float = c) -> bool:
            return not isna(top) and not isna(btm) and btm <= c <= top

        if allow_long and inside(bt, bb) and c <= bt:
            stall_long += 1
            if stall_long >= s.stall_bars:
                tp_long[i] = True
        else:
            stall_long = 0
        if allow_short and inside(ut, ub) and c >= ub:
            stall_short += 1
            if stall_short >= s.stall_bars:
                tp_short[i] = True
        else:
            stall_short = 0
        gap_ok = isna(last_stall) or i - last_stall > s.min_stall_gap
        pre_long = allow_long and stall_long == max(1, s.stall_bars - 1) and gap_ok
        pre_short = allow_short and stall_short == max(1, s.stall_bars - 1) and gap_ok
        if pre_long or pre_short or tp_long[i] or tp_short[i]:
            last_stall = i

    zones = bull[: s.ob_lookback] + bear[: s.ob_lookback] if s.ob_lookback > 0 else []
    return BayesResult(
        posterior,
        raw_long,
        raw_short,
        long_entry,
        short_entry,
        tp_long,
        tp_short,
        zones,
        [slow[1], slow[0], slow[2], slow[3]],
        [fast[1], fast[0], fast[2], fast[3]],
        demand,
        supply,
    )
