"""Smart money concepts on any chart timeframe: structure, fair value gaps, liquidity sweeps.

Concepts as in the public "smart money" / ICT vocabulary (and the open-source
smart-money-concepts library by joshyattridge, which inspired this; nothing is copied from it):

- Swing highs / lows: a bar whose high (low) beats the `SWING` bars on each side. A swing is
  known only `SWING` bars later (no look-ahead).
- Structure: a close above the last unbroken swing high is a bullish break. It is a BOS (break
  of structure) when structure was already up, a CHoCH (change of character) when it was down
  or unknown. Bearish breaks mirror it. The structure trend is the side of the last break.
- Fair value gaps (FVG): three bars where the third's low is above the first's high (bullish;
  bearish mirrors). Gaps smaller than `MIN_GAP_ATR` x ATR are noise and skipped. A gap is filled
  once a bar closes beyond its far edge.
- Liquidity sweeps: a wick through a swing high / low that closes back inside it (stops taken,
  then price returns).
- Premium / discount: above / below the middle of the latest swing range.

Signals (ideas for manual orders; nothing here trades): with structure up, the first time price
dips into an open bullish gap formed after the last swing low and a bar closes back above the
gap's bottom with a bullish body, buy at that close. The stop goes under the gap and that bar
(plus `STOP_ATR` x ATR); targets at 2R and 4R. Sells mirror it. Each gap gives one signal. A
signal scores 1, +1 in the discount (premium) half for a buy (sell), +1 after a sweep of the
opposite side within `SWEEP_BARS` bars.
"""

from __future__ import annotations

import bisect
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis.obsignals import has_mark
from engine.strategies.data import load_1m
from engine.strategies.ta import Bar, atr, ema, isna, resample

SWING = 3
MIN_GAP_ATR = 0.15
STOP_ATR = 0.2
SWEEP_BARS = 20
ATR_LEN = 14
MAX_MINUTES = 240
MAX_DAYS = 60.0
CACHE_MAX = 64
_CACHE: dict[tuple[str, int, float], tuple[float, int, dict[str, Any]]] = {}


@dataclass
class Gap:
    up: bool
    top: float
    btm: float
    time: int  # the middle bar's start
    i: int  # index of the third bar (the gap is known at its close)
    filled_at: int | None = None
    used: bool = False


@dataclass
class Smc:
    trend: str = "none"
    events: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    sweeps: list[dict[str, Any]] = field(default_factory=list)
    signals: list[dict[str, Any]] = field(default_factory=list)
    swing_high: float | None = None
    swing_low: float | None = None


def _r(v: float) -> float:
    return round(v, 2)


def analyse(bars: list[Bar], minutes: int) -> Smc:
    """Walk the closed bars oldest first; everything is decided at a bar's close."""
    out = Smc()
    n = len(bars)
    if n < 2 * SWING + 3:
        return out
    a = atr(bars, ATR_LEN)
    hi_sw: tuple[int, float] | None = None  # last confirmed, unbroken swing high
    lo_sw: tuple[int, float] | None = None
    last_hi: float | None = None  # last confirmed swing high / low (broken or not): the range
    last_lo: float | None = None
    last_lo_i = last_hi_i = -1
    last_sweep: dict[str, int] = {}  # "up" (a low swept: bullish) / "down" -> bar index
    sec = minutes * 60
    live: list[Gap] = []  # the gaps still open (out.gaps keeps them all, for the chart)
    for j in range(n):
        b = bars[j]
        # a swing becomes known SWING bars after its bar
        k = j - SWING
        if k >= SWING:
            win = bars[k - SWING : j + 1]
            if bars[k].high == max(x.high for x in win) and all(
                bars[k].high > x.high for x in bars[k + 1 : j + 1]
            ):
                hi_sw, last_hi, last_hi_i = (k, bars[k].high), bars[k].high, k
            if bars[k].low == min(x.low for x in win) and all(
                bars[k].low < x.low for x in bars[k + 1 : j + 1]
            ):
                lo_sw, last_lo, last_lo_i = (k, bars[k].low), bars[k].low, k
        aj = a[j]
        if isna(aj) or aj <= 0:
            continue
        # liquidity sweeps: a wick through a swing that closes back inside
        if hi_sw and b.high > hi_sw[1] and b.close < hi_sw[1]:
            out.sweeps.append({"time": b.time, "side": "down", "level": _r(hi_sw[1])})
            last_sweep["down"] = j
        if lo_sw and b.low < lo_sw[1] and b.close > lo_sw[1]:
            out.sweeps.append({"time": b.time, "side": "up", "level": _r(lo_sw[1])})
            last_sweep["up"] = j
        # structure breaks (on a close)
        if hi_sw and b.close > hi_sw[1]:
            kind = "BOS" if out.trend == "up" else "CHoCH"
            out.events.append({"time": b.time, "kind": kind, "side": "up",
                               "level": _r(hi_sw[1]), "from": bars[hi_sw[0]].time})  # fmt: skip
            out.trend, hi_sw = "up", None
        if lo_sw and b.close < lo_sw[1]:
            kind = "BOS" if out.trend == "down" else "CHoCH"
            out.events.append({"time": b.time, "kind": kind, "side": "down",
                               "level": _r(lo_sw[1]), "from": bars[lo_sw[0]].time})  # fmt: skip
            out.trend, lo_sw = "down", None
        # gaps filled by a close beyond their far edge (before new gaps and signals on this bar)
        for g in live:
            if g.i < j and (b.close < g.btm if g.up else b.close > g.top):
                g.filled_at = b.time
        live = [g for g in live if g.filled_at is None]  # only open gaps are looked at again
        # signals: the first dip into an open gap on the side of the structure
        for g in live:
            if g.used or g.filled_at is not None or g.i >= j:
                continue
            buy = g.up
            if out.trend != ("up" if buy else "down"):
                continue
            after_swing = g.i > (last_lo_i if buy else last_hi_i)
            touched = b.low <= g.top if buy else b.high >= g.btm
            held = (
                (b.close > g.btm and b.close > b.open)
                if buy
                else (b.close < g.top and b.close < b.open)
            )
            if not (after_swing and touched and held):
                continue
            g.used = True
            entry = b.close
            stop = (
                (min(g.btm, b.low) - STOP_ATR * aj) if buy else (max(g.top, b.high) + STOP_ATR * aj)
            )
            risk = abs(entry - stop)
            if risk <= 0:
                continue
            sgn = 1 if buy else -1
            score, why = 1, ["structure " + ("up" if buy else "down"), "back into a fair value gap"]
            if last_hi is not None and last_lo is not None and last_hi > last_lo:
                eq = (last_hi + last_lo) / 2
                if (buy and entry < eq) or (not buy and entry > eq):
                    score += 1
                    why.append("in the discount half" if buy else "in the premium half")
            sw = last_sweep.get("up" if buy else "down")
            if sw is not None and j - sw <= SWEEP_BARS:
                score += 1
                why.append("after a sweep of the " + ("lows" if buy else "highs"))
            out.signals.append({
                "time": b.time, "close_time": b.time + sec, "side": "buy" if buy else "sell",
                "entry": _r(entry), "stop": _r(stop), "risk_points": _r(risk),
                "target_2r": _r(entry + sgn * 2 * risk), "target_4r": _r(entry + sgn * 4 * risk),
                "trend": out.trend, "status": "idea", "score": score, "max": 3,
                "why": ", ".join(why),
                "zone": {"top": _r(g.top), "btm": _r(g.btm), "since": g.time},
            })  # fmt: skip
        # a new gap is known at this bar's close
        if j >= 2:
            p, m = bars[j - 2], bars[j - 1]
            if b.low > p.high and b.low - p.high >= MIN_GAP_ATR * aj:
                live.append(Gap(True, b.low, p.high, m.time, j))
                out.gaps.append(live[-1])
            elif b.high < p.low and p.low - b.high >= MIN_GAP_ATR * aj:
                live.append(Gap(False, p.low, b.high, m.time, j))
                out.gaps.append(live[-1])
    out.swing_high, out.swing_low = last_hi, last_lo
    return out


def summary(bars: list[Bar], minutes: int, days: float) -> dict[str, Any]:
    """What the chart and Jarvis read: events, open gaps near price, sweeps and signals of the
    last `days` days, the structure trend and the premium / discount range now."""
    s = analyse(bars, minutes)
    if not bars:
        return {"minutes": minutes, "trend": "none", "events": [], "gaps": [], "sweeps": [],
                "signals": [], "range": None, "last_bar": None}  # fmt: skip
    since = bars[-1].time - int(days * 86400)
    last = bars[-1].close
    open_gaps = [g for g in s.gaps if g.filled_at is None]
    above = sorted((g for g in open_gaps if g.btm > last), key=lambda g: g.btm)[:3]
    below = sorted((g for g in open_gaps if g.top < last), key=lambda g: -g.top)[:3]
    inside = [g for g in open_gaps if g.btm <= last <= g.top]
    rng = None
    if s.swing_high is not None and s.swing_low is not None and s.swing_high > s.swing_low:
        eq = (s.swing_high + s.swing_low) / 2
        rng = {"high": _r(s.swing_high), "low": _r(s.swing_low), "eq": _r(eq),
               "zone": "premium" if last > eq else "discount"}  # fmt: skip
    return {
        "minutes": minutes,
        "trend": s.trend,
        "events": [e for e in s.events if e["time"] >= since],
        "gaps": [
            {"side": "up" if g.up else "down", "top": _r(g.top), "btm": _r(g.btm), "since": g.time}
            for g in inside + above + below
        ],
        "sweeps": [x for x in s.sweeps if x["time"] >= since],
        "signals": [x for x in s.signals if x["time"] >= since],
        "range": rng,
        "last_bar": bars[-1].time,
        "price": _r(last),
    }


def trend_4h(one: list[Bar], n: int = 50) -> Callable[[int], int]:
    """The 4h trend at a time, for the lab's "with the 4h trend" row: +1 when the last closed 4h
    candle closed above its EMA `n`, -1 below, 0 before there is one (known at the 4h close)."""
    h4 = resample(one, 240)
    e = ema([b.close for b in h4], n)
    known = [b.time + 240 * 60 for b in h4]
    side = [0 if isna(x) else (1 if b.close > x else -1) for b, x in zip(h4, e, strict=True)]

    def at(t: int) -> int:
        i = bisect.bisect_right(known, t) - 1
        return side[i] if i >= 0 else 0

    return at


async def smc(
    pool: Any, symbol: str, minutes: int = 15, days: float = 5, *, now: float | None = None
) -> dict[str, Any]:
    """Smart money read of `symbol` on `minutes` candles (closed bars only), cached until a new
    1m candle is stored."""
    minutes = max(1, min(MAX_MINUTES, minutes))
    latest = await pool.fetchval(
        "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'", symbol
    )
    stamp = int(latest.timestamp()) if latest else 0
    days = round(max(0.1, min(MAX_DAYS, days)), 1)
    key = (symbol, minutes, days)
    hit = _CACHE.get(key)
    if hit and hit[1] == stamp and time.monotonic() - hit[0] < 600:
        return hit[2]
    # enough bars before the window for swings and ATR: at least 2 days or 120 bars
    warm = max(2.0, 120 * minutes / 1440)
    since = datetime.fromtimestamp(now or time.time(), UTC) - timedelta(days=days + warm)
    one = await load_1m(pool, symbol, since, mark=await has_mark(pool, symbol))
    bars = resample(one[:-1], minutes) if one else []  # the last 1m is forming
    if bars and bars[-1].time + minutes * 60 > (one[-1].time if one else 0):
        bars = bars[:-1]  # the last bar is still forming
    res = summary(bars, minutes, days)
    res["symbol"] = symbol
    if len(bars) < 2 * SWING + ATR_LEN:
        res["note"] = "not enough candles yet"
    if len(_CACHE) >= CACHE_MAX:  # the oldest read goes (callers pass a handful of windows)
        _CACHE.pop(min(_CACHE, key=lambda k: _CACHE[k][0]))
    _CACHE[key] = (time.monotonic(), stamp, res)
    return res


def describe(d: dict[str, Any], symbol: str) -> str:
    """One paragraph for Jarvis (and the bench): structure, last break, gaps, sweeps, signal."""
    m = d.get("minutes")
    if d.get("note") and not d.get("last_bar"):
        return f"No smart money read for {symbol} on {m}m: {d['note']}."
    parts = [f"{symbol} {m}m smart money: structure {d['trend']}"]
    ev = d.get("events") or []
    if ev:
        e = ev[-1]
        parts.append(f"last {e['kind']} {e['side']} through {e['level']}")
    if d.get("range"):
        r = d["range"]
        parts.append(f"price in the {r['zone']} half of {r['low']}-{r['high']} (middle {r['eq']})")
    gaps = d.get("gaps") or []
    if gaps:
        parts.append(
            "open gaps: "
            + "; ".join(
                f"{'bullish' if g['side'] == 'up' else 'bearish'} {g['btm']}-{g['top']}"
                for g in gaps[:4]
            )
        )
    sw = d.get("sweeps") or []
    if sw:
        x = sw[-1]
        parts.append(
            f"last sweep took the {'lows' if x['side'] == 'up' else 'highs'} at {x['level']}"
        )
    sig = (d.get("signals") or [])[-1:] or None
    if sig:
        s = sig[0]
        age = (d.get("last_bar") or s["time"]) - s["time"]
        parts.append(
            f"latest signal {s['side'].upper()} at {s['entry']} (stop {s['stop']},"
            f" 2R {s['target_2r']}, score {s['score']}/3: {s['why']}),"
            f" {round(age / 60)} min before the last bar"
        )
    else:
        parts.append("no signal in the window")
    return "; ".join(parts) + "."
