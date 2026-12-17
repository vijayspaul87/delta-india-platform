"""FRVP (fixed range volume profile) on the server, as the chart draws it, and the POC retest.

The chart's automatic FRVP 1 (web/src/indicator/frvp.ts) profiles the last big swing: from the
highest high / lowest low of the last 3 days of 30m candles (a 61.8 % move back from its end
starts a new leg) to the latest candle. Its POC is the price traded most over that range.

POC retest idea (owner's request, 2026-12-17: "how do we trade at FRVP"): with the 4h trend,
price pulls back to the FRVP 1 POC from the trend's side and a `minutes` candle rejects it
(the trend's colour, closed in its outer 40 %, back on the trend's side of the POC). Entry the
close, stop just beyond the POC or the candle's end (0.3-1.5 % away), target 2R. An idea for
manual orders, measured in paper (strategy frvp_poc) and backtested with
`bash scripts/server.sh frvp-backtest`; nothing here trades.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from typing import Any

from engine.strategies.ta import Bar

SWING_DAYS = 3
VA_SHARE = 0.7
ROWS = 70
TOUCH = 0.001  # the candle reached within 0.1 % of the POC
STOP_PAD = 0.001  # the stop 0.1 % beyond the POC / the candle's end
MIN_STOP = 0.003
MAX_STOP = 0.015
COOLDOWN_S = 2 * 3600  # one idea per side every 2 h


def swing_leg(bars: Sequence[Bar]) -> tuple[int, int, str] | None:
    """(from, to, "up" / "down") of the last big swing in these 30m bars (the last
    SWING_DAYS days of them): web/src/indicator/frvp.ts swingLeg."""
    if not bars:
        return None
    since = bars[-1].time - SWING_DAYS * 86400
    recent = [b for b in bars if b.time > since]
    if len(recent) < 10:
        return None
    hi = max(recent, key=lambda b: b.high)  # max / min keep the first on a tie, as the chart
    lo = min(recent, key=lambda b: b.low)
    down = hi.time < lo.time
    start, end = (hi, lo) if down else (lo, hi)
    size = hi.high - lo.low
    after = [b for b in recent if b.time > end.time]
    if after:
        if down:
            back = max(after, key=lambda b: b.high)  # the bounce high after a down leg
            moved = back.high - end.low
        else:
            back = min(after, key=lambda b: b.low)
            moved = end.high - back.low
        if moved >= 0.618 * size:
            start, end = end, back
    up = True if start.time == lo.time else False if start.time == hi.time else not down
    return start.time, end.time, "up" if up else "down"


def profile(bars: Sequence[Bar], n_rows: int = ROWS) -> dict[str, float] | None:
    """POC, VAH and VAL of these bars: each bar's volume spread evenly over the rows it
    touched (one unit each when there is no volume: a time profile), as on the chart."""
    if len(bars) < 3:
        return None
    top = max(b.high for b in bars)
    bottom = min(b.low for b in bars)
    if not top > bottom:
        return None
    by_volume = any(b.volume > 0 for b in bars)
    step = (top - bottom) / n_rows
    tot = [0.0] * n_rows
    for b in bars:
        v = b.volume if by_volume else 1.0
        if not v > 0:
            continue
        i0 = max(0, min(n_rows - 1, math.floor((b.low - bottom) / step)))
        i1 = max(i0, min(n_rows - 1, math.ceil((b.high - bottom) / step) - 1))
        each = v / (i1 - i0 + 1)
        for i in range(i0, i1 + 1):
            tot[i] += each
    pi = max(range(n_rows), key=lambda i: (tot[i], -i))  # the lowest row on a tie
    lo = hi = pi
    acc, total = tot[pi], sum(tot)
    while acc < VA_SHARE * total and (lo > 0 or hi < n_rows - 1):
        up = tot[hi + 1] if hi < n_rows - 1 else -1.0
        dn = tot[lo - 1] if lo > 0 else -1.0
        if up >= dn:
            hi += 1
            acc += tot[hi]
        else:
            lo -= 1
            acc += tot[lo]
    return {
        "poc": bottom + (pi + 0.5) * step,
        "vah": bottom + (hi + 1) * step,
        "val": bottom + lo * step,
    }


def frvp_series(z30: Sequence[Bar], prof: Sequence[Bar], from_k: int = 0) -> list[Any]:
    """Per closed 30m candle k (from `from_k` on): the FRVP 1 as it stood at its close
    ({"poc", "vah", "val", "from", "dir"}) or None. `prof`: the candles the profile is built
    from (15m: close to the chart's, quick enough for a 180-day backtest)."""
    out: list[Any] = [None] * len(z30)
    times = [b.time for b in z30]
    ptimes = [b.time for b in prof]
    for k in range(from_k, len(z30)):
        a = bisect.bisect_left(times, z30[k].time - SWING_DAYS * 86400 - 1800)
        leg = swing_leg(z30[a : k + 1])
        if leg is None:
            continue
        end_t = z30[k].time + 1800  # the profile runs to this candle's close
        i0 = bisect.bisect_left(ptimes, leg[0])
        i1 = bisect.bisect_left(ptimes, end_t)
        pr = profile(prof[i0:i1])
        if pr is not None:
            out[k] = {**pr, "from": leg[0], "dir": leg[2]}
    return out


def poc_retests(
    ltf: Sequence[Bar],
    minutes: int,
    z30: Sequence[Bar],
    frvp_at: Sequence[Any],
    trend: Sequence[int],
    since: float,
) -> list[dict[str, Any]]:
    """POC retest ideas on closed `minutes` candles from `since` on. `frvp_at[k]`: the FRVP 1
    at 30m candle k's close (frvp_series); `trend[i]`: the 4h trend at ltf candle i's close."""
    out: list[dict[str, Any]] = []
    ztimes = [b.time for b in z30]
    last: dict[int, int] = {}
    for i in range(1, len(ltf)):
        b, prev = ltf[i], ltf[i - 1]
        if b.time < since:
            continue
        close_t = b.time + minutes * 60
        # the FRVP of the last 30m candle closed by this candle's close
        k = bisect.bisect_right(ztimes, close_t - 1800) - 1
        f = frvp_at[k] if 0 <= k < len(frvp_at) else None
        side = trend[i] if i < len(trend) else 0
        if f is None or side == 0 or close_t - last.get(side, -(10**12)) < COOLDOWN_S:
            continue
        poc = f["poc"]
        buy = side == 1
        rng = b.high - b.low
        reached = b.low <= poc * (1 + TOUCH) if buy else b.high >= poc * (1 - TOUCH)
        back = b.close > poc if buy else b.close < poc
        from_side = prev.close > poc if buy else prev.close < poc  # a pullback, not a cross
        colour = b.close > b.open if buy else b.close < b.open
        outer = rng > 0 and ((b.close - b.low) if buy else (b.high - b.close)) >= 0.6 * rng
        if not (reached and back and from_side and colour and outer):
            continue
        stop = min(poc, b.low) * (1 - STOP_PAD) if buy else max(poc, b.high) * (1 + STOP_PAD)
        if abs(b.close - stop) < b.close * MIN_STOP:
            stop = b.close - side * b.close * MIN_STOP
        risk = abs(b.close - stop)
        if risk > b.close * MAX_STOP:
            continue
        last[side] = close_t
        tr = "up" if buy else "down"
        out.append(
            {
                "time": b.time,
                "close_time": close_t,
                "side": "buy" if buy else "sell",
                "entry": round(b.close, 1),
                "stop": round(stop, 1),
                "risk_points": round(risk, 1),
                "target_2r": round(b.close + side * 2 * risk, 1),
                "target_4r": round(b.close + side * 4 * risk, 1),
                "trend": tr,
                "status": "frvp",
                "level": round(poc, 1),
                "why": f"retest of the FRVP 1 POC {poc:,.1f} (swing {f['dir']}) with the 4h"
                f" trend {tr}: a {minutes}m candle rejected it",
                "zone": None,
                "value_area_then": {
                    "val": round(f["val"], 1),
                    "vah": round(f["vah"], 1),
                    "poc": round(poc, 1),
                },
            }
        )
    return out
