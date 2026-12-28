"""The chart's MACD pane as words, for Jarvis (web/src/indicator/studies.ts draws the same: EMA 12 -
EMA 26, signal = the SIMPLE average of 9, CM_Ult_MacD_MTF's defaults). Closed candles only.

Information only: on years of prices its crosses lost after fees (docs/strategies/macd.md), so
nothing alerts, scores or trades on it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from engine.analysis.chartpatterns import candles
from engine.strategies.ta import Bar, ema, isna, sma

FAST, SLOW, SIGNAL = 12, 26, 9
IST = timezone(timedelta(hours=5, minutes=30))


def lines(close: Sequence[float]) -> tuple[list[float], list[float]]:
    """(MACD, signal), one value per close, na until they exist."""
    m = [a - b for a, b in zip(ema(close, FAST), ema(close, SLOW), strict=True)]
    return m, list(sma(m, SIGNAL))


def read(bars: Sequence[Bar]) -> dict[str, Any] | None:
    """The last closed candle's MACD, its histogram's direction and the newest cross."""
    m, s = lines([b.close for b in bars])
    h = [a - b for a, b in zip(m, s, strict=True)]
    if len(h) < 2 or isna(h[-1]) or isna(h[-2]):
        return None
    cross = next(
        (i for i in range(len(h) - 1, 0, -1)
         if not isna(h[i - 1]) and (h[i] >= 0) != (h[i - 1] >= 0)), None)  # fmt: skip
    return {
        "macd": m[-1], "signal": s[-1], "hist": h[-1], "up": h[-1] >= 0,
        "growing": abs(h[-1]) > abs(h[-2]), "over_zero": m[-1] >= 0,
        "cross_at": bars[cross].time if cross else None,
        "cross_price": bars[cross].close if cross else None,
        "cross_ago": len(h) - 1 - cross if cross else None,
    }  # fmt: skip


async def text(pool: Any, symbol: str, frame: str, minutes: int) -> str:
    r = read(await candles(pool, symbol, minutes, 300))
    if r is None:
        return f"{frame}: not enough candles for a MACD yet."
    out = (
        f"{frame}: MACD {r['macd']:.2f} {'over' if r['up'] else 'under'} its signal"
        f" {r['signal']:.2f} ({'momentum up' if r['up'] else 'momentum down'},"
        f" {'growing' if r['growing'] else 'fading'}), {'over' if r['over_zero'] else 'under'} zero"
    )
    if r["cross_at"]:
        at = datetime.fromtimestamp(r["cross_at"], IST)
        out += (f"; last cross {'up' if r['up'] else 'down'} {r['cross_ago']} candles ago"
                f" ({at:%d %b %H:%M} IST at {r['cross_price']:,.1f})")  # fmt: skip
    return out + "."
