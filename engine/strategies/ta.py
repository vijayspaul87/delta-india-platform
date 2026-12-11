"""Pine Script-style series helpers in plain Python (no numpy), for strategies and backtests.

`nan` plays Pine's `na`: comparisons with it are false and arithmetic with it gives nan, so
results line up bar by bar with TradingView and with the web chart's TypeScript port
(web/src/indicator/series.ts). Every function returns one value per bar.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

NA = math.nan
Series = list[float]


def isna(v: float) -> bool:
    return v != v  # nan is the only value not equal to itself


def nz(v: float, r: float = 0.0) -> float:
    return r if isna(v) else v


@dataclass(frozen=True, slots=True)
class Bar:
    time: int  # bar start, epoch seconds
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


def sma(src: Sequence[float], n: int) -> Series:
    """ta.sma: na until `n` bars, and while any value in the window is na."""
    out = [NA] * len(src)
    total = 0.0
    nas = 0
    for i, v in enumerate(src):
        if isna(v):
            nas += 1
        else:
            total += v
        if i >= n:
            old = src[i - n]
            if isna(old):
                nas -= 1
            else:
                total -= old
        if i >= n - 1 and nas == 0:
            out[i] = total / n
    return out


def _seeded(src: Sequence[float], n: int, alpha: float) -> Series:
    """Pine's recursive average seeded with ta.sma (reference ta.ema / ta.rma)."""
    seed = sma(src, n)
    out = [NA] * len(src)
    prev = NA
    for i, v in enumerate(src):
        prev = seed[i] if isna(prev) else alpha * v + (1 - alpha) * prev
        out[i] = prev
    return out


def ema(src: Sequence[float], n: int) -> Series:
    return _seeded(src, n, 2 / (n + 1))


def rma(src: Sequence[float], n: int) -> Series:
    return _seeded(src, n, 1 / n)


def vwma(src: Sequence[float], vol: Sequence[float], n: int) -> Series:
    pv = sma([s * v for s, v in zip(src, vol, strict=True)], n)
    vv = sma(vol, n)
    return [p / v if v else NA for p, v in zip(pv, vv, strict=True)]


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float]) -> Series:
    """ta.tr (handle_na = false): na on the first bar."""
    out = [NA] * len(high)
    for i in range(1, len(high)):
        c1 = close[i - 1]
        out[i] = max(high[i] - low[i], abs(high[i] - c1), abs(low[i] - c1))
    return out


def atr(bars: Sequence[Bar], n: int) -> Series:
    return rma(
        true_range([b.high for b in bars], [b.low for b in bars], [b.close for b in bars]), n
    )


def change(src: Sequence[float]) -> Series:
    return [NA] + [src[i] - src[i - 1] for i in range(1, len(src))]


def highest(src: Sequence[float], n: int) -> Series:
    return [NA if i < n - 1 else max(src[i - n + 1 : i + 1]) for i in range(len(src))]


def lowest(src: Sequence[float], n: int) -> Series:
    return [NA if i < n - 1 else min(src[i - n + 1 : i + 1]) for i in range(len(src))]


def at(src: Sequence[float], i: int, back: int = 0) -> float:
    """src[back] at bar i (Pine history reference); na before the first bar."""
    j = i - back
    return src[j] if 0 <= j < len(src) else NA


def crossover(a: Sequence[float], level: float, i: int) -> bool:
    return at(a, i) > level and at(a, i, 1) <= level


def crossunder(a: Sequence[float], level: float, i: int) -> bool:
    return at(a, i) < level and at(a, i, 1) >= level


def barssince(cond: Sequence[bool]) -> Series:
    out = [NA] * len(cond)
    last = -1
    for i, c in enumerate(cond):
        if c:
            last = i
        out[i] = NA if last < 0 else float(i - last)
    return out


def bucket_start(t: int, minutes: int) -> int:
    """Start of the `minutes` bar containing epoch second t, counted from midnight UTC (as
    TradingView aligns intraday bars on 24/7 markets; same rule as /market/candles)."""
    day = t // 86400 * 86400
    return day + (t - day) // 60 // minutes * minutes * 60


def resample(bars: Sequence[Bar], minutes: int) -> list[Bar]:
    """Merge bars (oldest first) into `minutes` bars aligned to midnight UTC."""
    out: list[Bar] = []
    cur: list[float] | None = None
    start = -1
    for b in bars:
        s = bucket_start(b.time, minutes)
        if cur is None or s != start:
            if cur is not None:
                out.append(Bar(start, cur[0], cur[1], cur[2], cur[3], cur[4]))
            start = s
            cur = [b.open, b.high, b.low, b.close, b.volume]
            continue
        cur[1] = max(cur[1], b.high)
        cur[2] = min(cur[2], b.low)
        cur[3] = b.close
        cur[4] += b.volume
    if cur is not None:
        out.append(Bar(start, cur[0], cur[1], cur[2], cur[3], cur[4]))
    return out
