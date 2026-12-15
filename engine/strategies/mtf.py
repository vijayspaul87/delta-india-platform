"""Multi-timeframe trend strategy ("mtf_trend").

The higher timeframe (default 1h) sets the direction, re-read at the start of each hour from
the hour that just closed. The lower timeframe (default 3m or 7m) times entries in that
direction with three setups:

- pullback: the 1h trend is up, the 3m/7m trend is up (EMA fast > slow), price dips to the
  slow EMA and a bullish candle closes back above the fast EMA;
- reversal: the 1h trend has just turned up (within `reversal_hours`) and the lower timeframe
  confirms it with a change of character (a close above its last swing high after a down
  structure);
- bos_retest: the 1h trend is up, the lower timeframe breaks structure upward (close above the
  last swing high), then price comes back to the broken level and a bullish candle closes
  above it (the level held).

Mirrored for shorts. Every entry has a stop beyond the setup's swing (plus an ATR buffer) and a
target at `rr` times the risk; positions are closed when the 1h trend turns against them.
Signals are evaluated on closed bars only and acted on at the next bar's open.

Pure functions: the backtester and (later) the live strategy runner call the same `evaluate`.
"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from dataclasses import dataclass, field, fields
from typing import Any

from engine.strategies.bayes import BayesSettings, OrderBlock, compute_bayes
from engine.strategies.structure import market_structure
from engine.strategies.ta import NA, Bar, atr, ema, isna, resample

STRATEGY_NAME = "mtf_trend"


@dataclass
class MtfParams:
    # market and size (used by the live runner; the backtester takes risk_pct)
    symbol: str = "ETHUSD"  # TradingView alerts trade BTCUSD: keep them apart (net positions)
    risk_pct: float = 0.5  # % of equity risked per trade (stop distance x size)
    max_contracts: int = 50  # hard cap per order
    ltf_minutes: int = 7
    htf_minutes: int = 240
    # higher-timeframe trend: "bayes" (the owner's indicator), "ema" or "both"
    htf_mode: str = "ema"
    htf_bayes_length: int = 100
    htf_bayes_gap_length: int = 80
    htf_bayes_gap: int = 50
    htf_margin: float = 0.03  # posterior must clear 0.5 by this much
    htf_ema_fast: int = 50
    htf_ema_slow: int = 200
    # lower timeframe
    ltf_ema_fast: int = 20
    ltf_ema_slow: int = 50
    atr_len: int = 14
    swing_k: int = 3
    pullback_lookback: int = 10  # bars back that the dip to the slow EMA may have happened
    pullback_touch_atr: float = 0.2  # "touched" = low within this many ATR of the slow EMA
    # order-block retest: trade back into the newest unbroken band, in the trend
    trend_source: str = "htf"  # htf (the trend timeframe) | ltf_bayes (the indicator on entries)
    ob_len: int = 14  # order-block swing look-back (the indicator's input)
    ob_max_age_bars: int = 300  # ignore bands older than this (in zone-timeframe bars)
    # order-block zones from another (higher) timeframe, entries on this one; 0 = same
    zone_minutes: int = 0
    zone_atr: bool = False  # size stops and the trail by the zone timeframe's ATR
    strong_close: bool = False  # the entry candle closes in its top (long) / bottom 40 %
    reversal_hours: int = 3
    retest_bars: int = 20  # how long after a BOS a retest still counts
    retest_atr: float = 0.15
    stop_atr: float = 0.25  # stop buffer beyond the swing
    min_stop_atr: float = 0.5  # stops tighter than this are widened (noise)
    min_stop_pct: float = 0.6  # ...and at least this % of price, so fees stay a small part of 1R
    max_stop_atr: float = 4.0  # setups needing a wider stop are skipped
    # execution and exits (used by the backtester and the live runner alike)
    entry_mode: str = "limit"  # limit (maker, at the signal close) | market
    limit_bars: int = 3  # bars a limit entry may rest before it is cancelled
    rr: float = 0.0  # fixed target at rr x risk; 0 = no target (trail instead)
    breakeven_r: float = 0.0  # move the stop to entry after this many R (0 = off)
    # value-area filter: trade only when the entry price is inside the range where price spent
    # 70 % of its time over the last N days (30m market profile); 0 = off
    value_area_days: int = 0
    trail_atr: float = 6.0  # trailing stop distance in lower-timeframe ATR (0 = off)
    trail_after_r: float = 1.0  # start trailing once the trade is this many R in profit
    max_hold_bars: int = 100_000
    exit_on_htf_flip: bool = True
    setups: list[str] = field(default_factory=lambda: ["pullback"])

    @classmethod
    def from_params(cls, params: dict[str, Any] | None) -> MtfParams:
        p = cls()
        for f in fields(cls):
            v = (params or {}).get(f.name)
            if v is None:
                continue
            cur = getattr(p, f.name)
            if isinstance(cur, bool):
                if isinstance(v, bool):
                    setattr(p, f.name, v)
            elif isinstance(cur, int):
                if isinstance(v, int | float) and not isinstance(v, bool):
                    setattr(p, f.name, round(v))
            elif isinstance(cur, float):
                if isinstance(v, int | float) and not isinstance(v, bool):
                    setattr(p, f.name, float(v))
            elif isinstance(cur, str):
                if isinstance(v, str):
                    setattr(p, f.name, v)
            elif isinstance(cur, list) and isinstance(v, list):
                setattr(p, f.name, [x for x in v if isinstance(x, str)])
        return p


@dataclass(frozen=True)
class Signal:
    bar: int  # lower-timeframe bar whose close produced it; enter at the next open
    side: int  # +1 long, -1 short
    setup: str
    stop: float
    target: float
    price: float = 0.0  # close of the signal bar (limit entries rest here)
    note: str = ""


@dataclass
class Evaluation:
    htf_trend: list[int]  # per lower-timeframe bar: 1h trend known at that bar's close
    signals: list[Signal | None]
    atr: list[float]


def htf_trend_series(htf: Sequence[Bar], p: MtfParams) -> list[int]:
    close = [b.close for b in htf]
    ef = ema(close, p.htf_ema_fast)
    es = ema(close, p.htf_ema_slow)
    post: list[float] = []
    if p.htf_mode in ("bayes", "both"):
        bs = BayesSettings(
            length=p.htf_bayes_length, gap_length=p.htf_bayes_gap_length, gap=p.htf_bayes_gap
        )
        post = compute_bayes(htf, bs).posterior
    out: list[int] = []
    for i in range(len(htf)):
        ema_dir = 0
        if not isna(ef[i]) and not isna(es[i]):
            if ef[i] > es[i] and close[i] > es[i]:
                ema_dir = 1
            elif ef[i] < es[i] and close[i] < es[i]:
                ema_dir = -1
        bayes_dir = 0
        if post:
            if post[i] > 0.5 + p.htf_margin:
                bayes_dir = 1
            elif post[i] < 0.5 - p.htf_margin:
                bayes_dir = -1
        if p.htf_mode == "ema":
            out.append(ema_dir)
        elif p.htf_mode == "bayes":
            out.append(bayes_dir)
        else:
            out.append(ema_dir if ema_dir == bayes_dir else 0)
    return out


def zone_at(
    ltf: Sequence[Bar], zone: Sequence[Bar], ltf_minutes: int, zone_minutes: int
) -> list[int]:
    """For each entry bar, the index of the last zone bar closed by that bar's close (-1 if
    none yet): no zone from an unfinished higher-timeframe bar."""
    out, k = [], -1
    for b in ltf:
        close_t = b.time + ltf_minutes * 60
        while k + 1 < len(zone) and zone[k + 1].time + zone_minutes * 60 <= close_t:
            k += 1
        out.append(k)
    return out


def evaluate(
    ltf: Sequence[Bar],
    htf: Sequence[Bar],
    p: MtfParams,
    zone: Sequence[Bar] | None = None,
) -> Evaluation:
    """Signals per closed lower-timeframe bar. `ltf` bars must be closed except possibly the
    last; callers act only on closed bars. `zone`: bars of `p.zone_minutes` (when set) for the
    order-block zones; each entry bar sees only zone bars closed by its own close."""
    n = len(ltf)
    ltf_span = p.ltf_minutes * 60
    # the 1h value known at each 3m bar's close = last 1h bar with start + 1h <= bar close
    trend_h = htf_trend_series(htf, p)
    htf_at: list[int] = []
    j = -1
    for b in ltf:
        bar_close = b.time + ltf_span
        while j + 1 < len(htf) and htf[j + 1].time + p.htf_minutes * 60 <= bar_close:
            j += 1
        htf_at.append(trend_h[j] if j >= 0 else 0)

    need_obs = "ob_retest" in p.setups or p.trend_source == "ltf_bayes"
    demand: list[OrderBlock | None] = [None] * n
    supply: list[OrderBlock | None] = [None] * n
    if need_obs:
        lb = compute_bayes(ltf, BayesSettings(ob_len=p.ob_len))
        demand, supply = lb.demand, lb.supply
        if p.zone_minutes and zone:
            zb = compute_bayes(zone, BayesSettings(ob_len=p.ob_len))
            zat = zone_at(ltf, zone, p.ltf_minutes, p.zone_minutes)
            demand = [zb.demand[k] if k >= 0 else None for k in zat]
            supply = [zb.supply[k] if k >= 0 else None for k in zat]
        if p.trend_source == "ltf_bayes":
            htf_at = [
                1 if x > 0.5 + p.htf_margin else -1 if x < 0.5 - p.htf_margin else 0
                for x in lb.posterior
            ]
    traded_zones: set[tuple[str, int]] = set()
    close = [b.close for b in ltf]
    ef = ema(close, p.ltf_ema_fast)
    es = ema(close, p.ltf_ema_slow)
    a = atr(ltf, p.atr_len)
    if p.zone_minutes and zone and p.zone_atr:
        za = atr(zone, p.atr_len)
        a = [za[k] if k >= 0 else NA for k in zone_at(ltf, zone, p.ltf_minutes, p.zone_minutes)]
    zone_span = (p.zone_minutes if p.zone_minutes and zone else p.ltf_minutes) * 60
    st = market_structure(ltf, p.swing_k)

    signals: list[Signal | None] = [None] * n
    flip_bar_up = flip_bar_down = -(10**9)
    last_bos_up: tuple[int, float] | None = None
    last_bos_down: tuple[int, float] | None = None
    bars_per_hour = max(1, (60 // p.ltf_minutes) if p.ltf_minutes else 1)

    def stop_ok(side: int, entry: float, stop: float, atr_v: float) -> float | None:
        dist = (entry - stop) * side
        if dist <= 0 or dist > p.max_stop_atr * atr_v:
            return None
        floor = max(p.min_stop_atr * atr_v, entry * p.min_stop_pct / 100)
        if dist < floor:
            stop, dist = entry - side * floor, floor
        return stop

    for i in range(1, n):
        t = htf_at[i]
        if t == 1 and htf_at[i - 1] != 1:
            flip_bar_up = i
        if t == -1 and htf_at[i - 1] != -1:
            flip_bar_down = i
        s = st[i]
        if s.bos_up or s.choch_up:
            last_bos_up = (i, s.broken_level)
        if s.bos_down or s.choch_down:
            last_bos_down = (i, s.broken_level)
        av = a[i]
        if isna(av) or isna(es[i]) or av <= 0:
            continue
        b = ltf[i]
        c = b.close
        sig: Signal | None = None
        for side in (1, -1):
            if t != side or sig is not None:
                continue
            bull_candle = (c > b.open) if side == 1 else (c < b.open)
            lo_k = max(0, i - p.pullback_lookback)
            # pullback in the trend
            if "pullback" in p.setups and bull_candle:
                trend_ok = ef[i] > es[i] if side == 1 else ef[i] < es[i]
                window = ltf[lo_k : i + 1]
                if side == 1:
                    touched = any(
                        x.low <= es[lo_k + k] + p.pullback_touch_atr * av
                        for k, x in enumerate(window)
                    )
                    reclaim = c > ef[i] and ltf[i - 1].close <= ef[i - 1]
                    swing = min(x.low for x in window)
                else:
                    touched = any(
                        x.high >= es[lo_k + k] - p.pullback_touch_atr * av
                        for k, x in enumerate(window)
                    )
                    reclaim = c < ef[i] and ltf[i - 1].close >= ef[i - 1]
                    swing = max(x.high for x in window)
                if trend_ok and touched and reclaim:
                    stop = stop_ok(side, c, swing - side * p.stop_atr * av, av)
                    if stop is not None:
                        sig = Signal(i, side, "pullback", stop, c + side * p.rr * abs(c - stop), c)
            # order-block retest: back into the newest unbroken band and rejected from it
            if sig is None and "ob_retest" in p.setups and bull_candle:
                z = demand[i] if side == 1 else supply[i]
                rng = b.high - b.low
                strong = not p.strong_close or (
                    rng > 0 and ((c - b.low) if side == 1 else (b.high - c)) >= 0.6 * rng
                )
                if z is not None and strong and (z.side, z.loc) not in traded_zones:
                    age = (b.time - z.loc) // zone_span if zone_span else 0
                    if side == 1:
                        tapped = b.low <= z.top and c > z.top and b.low >= z.btm - 0.5 * av
                    else:
                        tapped = b.high >= z.btm and c < z.btm and b.high <= z.top + 0.5 * av
                    if tapped and 0 < age <= p.ob_max_age_bars:
                        edge = z.btm if side == 1 else z.top
                        stop = stop_ok(side, c, edge - side * p.stop_atr * av, av)
                        if stop is not None:
                            traded_zones.add((z.side, z.loc))
                            tgt = c + side * p.rr * abs(c - stop)
                            sig = Signal(i, side, "ob_retest", stop, tgt, c)
            # reversal: fresh 1h flip confirmed by a lower-timeframe change of character
            if sig is None and "reversal" in p.setups:
                fresh = (i - (flip_bar_up if side == 1 else flip_bar_down)) <= (
                    p.reversal_hours * bars_per_hour
                )
                choch = s.choch_up if side == 1 else s.choch_down
                if fresh and choch:
                    swing = s.swing_low if side == 1 else s.swing_high
                    if not isna(swing):
                        stop = stop_ok(side, c, swing - side * p.stop_atr * av, av)
                        if stop is not None:
                            tgt = c + side * p.rr * abs(c - stop)
                            sig = Signal(i, side, "reversal", stop, tgt, c)
            # break of structure, then a retest of the broken level that holds
            if sig is None and "bos_retest" in p.setups and bull_candle:
                bos = last_bos_up if side == 1 else last_bos_down
                if bos is not None and 0 < i - bos[0] <= p.retest_bars:
                    level = bos[1]
                    since = ltf[bos[0] + 1 : i + 1]
                    if side == 1:
                        retest = b.low <= level + p.retest_atr * av and c > level
                        held = all(x.close > level - p.retest_atr * av for x in since)
                        swing = min(x.low for x in since)
                    else:
                        retest = b.high >= level - p.retest_atr * av and c < level
                        held = all(x.close < level + p.retest_atr * av for x in since)
                        swing = max(x.high for x in since)
                    if retest and held:
                        stop = stop_ok(side, c, swing - side * p.stop_atr * av, av)
                        if stop is not None:
                            sig = Signal(
                                i, side, "bos_retest", stop, c + side * p.rr * abs(c - stop), c
                            )
                            if side == 1:
                                last_bos_up = None  # one entry per break
                            else:
                                last_bos_down = None
        signals[i] = sig
    if p.value_area_days > 0:
        signals = value_area_filter(ltf, zone, p, signals)
    return Evaluation(htf_at, signals, a)


VA_SHARE = 0.7  # the value area holds 70 % of the time spent
VA_STEP = 0.001  # price levels 0.1 % apart


def value_area(bars: Sequence[Bar], days: int, minutes: int) -> tuple[float, float] | None:
    """(low, high) of the value area of these bars (the last `days` days of `minutes`
    candles): the range around the most visited price holding 70 % of the time (TPO count:
    each candle counts once at every 0.1 % level it touched). None without enough history."""
    need = days * 24 * 60 // minutes
    if len(bars) < need * 0.83:
        return None
    step = bars[-1].close * VA_STEP
    count: dict[int, int] = {}
    for b in bars:
        for k in range(int(b.low // step), int(b.high // step) + 1):
            count[k] = count.get(k, 0) + 1
    total = sum(count.values())
    poc = max(count, key=lambda k: count[k])
    lo = hi = poc
    acc = count[poc]
    while acc < VA_SHARE * total:
        up, dn = count.get(hi + 1, 0), count.get(lo - 1, 0)
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    return lo * step, (hi + 1) * step


def value_area_filter(
    ltf: Sequence[Bar], zone: Sequence[Bar] | None, p: MtfParams, signals: list[Signal | None]
) -> list[Signal | None]:
    """Drop signals whose entry price is outside the value area of the `value_area_days` days
    before the signal bar's close (30m profile; only candles closed by then)."""
    if p.zone_minutes == 30 and zone:
        prof, minutes = list(zone), 30
    elif p.ltf_minutes <= 30:
        prof, minutes = resample(ltf, 30), 30
    else:
        prof, minutes = list(ltf), p.ltf_minutes
    times = [b.time for b in prof]
    span = p.ltf_minutes * 60
    keep = p.value_area_days * 24 * 60 // minutes
    out: list[Signal | None] = []
    for i, s in enumerate(signals):
        if s is not None:
            close_t = ltf[i].time + span
            j = bisect.bisect_right(times, close_t - minutes * 60)  # profile bars closed by then
            va = value_area(prof[max(0, j - keep) : j], p.value_area_days, minutes)
            if va is None or not (va[0] <= s.price <= va[1]):
                s = None
        out.append(s)
    return out
