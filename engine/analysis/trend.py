"""Multi-timeframe trend report for BTC / ETH (Mattermost `/trend`, read-only).

Rule-based and explainable, not a prediction: per timeframe the close against EMA 20 / 50,
RSI 14, ATR 14 and the 20-bar change; a weighted bias (higher timeframes count more); support
and resistance from recent 1h / 4h highs and lows; funding; and the latest major news. The
"what to do" line follows fixed rules from that bias. It never places or proposes orders
through the system: trading stays in the app (Risk -> Execution).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from engine.strategies.ta import Bar, atr, ema, isna, rma

TIMEFRAMES = (("15m", 1), ("1h", 2), ("4h", 3), ("1d", 3))  # (resolution, weight)
MIN_BARS = 55


@dataclass
class Frame:
    tf: str
    close: float
    ema20: float
    ema50: float
    rsi: float
    atr_pct: float
    change_pct: float
    trend: int  # +1 up, -1 down, 0 mixed

    @property
    def label(self) -> str:
        return {1: "up", -1: "down", 0: "mixed"}[self.trend]


@dataclass
class Report:
    symbol: str
    price: float
    frames: list[Frame]
    score: int
    max_score: int
    bias: str  # strong up | up | neutral | down | strong down
    support: float | None
    resistance: float | None
    stop_distance: float | None  # 1.5 x ATR(1h), in price
    action: str
    notes: list[str] = field(default_factory=list)
    funding_pct: float | None = None
    news: list[dict[str, Any]] = field(default_factory=list)


def rsi(closes: list[float], n: int = 14) -> float:
    if len(closes) <= n:
        return float("nan")
    ups = [max(b - a, 0.0) for a, b in itertools.pairwise(closes)]
    downs = [max(a - b, 0.0) for a, b in itertools.pairwise(closes)]
    up, down = rma(ups, n)[-1], rma(downs, n)[-1]
    if isna(up) or isna(down):
        return float("nan")
    return 100.0 if down == 0 else 100 - 100 / (1 + up / down)


def frame(tf: str, bars: list[Bar]) -> Frame | None:
    if len(bars) < MIN_BARS:
        return None
    closes = [b.close for b in bars]
    c, e20, e50 = closes[-1], ema(closes, 20)[-1], ema(closes, 50)[-1]
    a = atr(bars, 14)[-1]
    trend = 1 if c > e20 > e50 else -1 if c < e20 < e50 else 0
    return Frame(
        tf, c, e20, e50, rsi(closes), a / c * 100 if c else 0.0, (c / closes[-21] - 1) * 100, trend
    )


def bias_of(score: int, max_score: int) -> str:
    r = score / max_score if max_score else 0
    if r >= 0.75:
        return "strong up"
    if r >= 0.3:
        return "up"
    if r <= -0.75:
        return "strong down"
    if r <= -0.3:
        return "down"
    return "neutral"


def action_for(
    bias: str, h1: Frame | None, price: float, sup: float | None, res: float | None
) -> tuple[str, list[str]]:
    notes = []
    rsi1 = h1.rsi if h1 else float("nan")
    hot, cold = (not isna(rsi1) and rsi1 >= 70), (not isna(rsi1) and rsi1 <= 30)
    if hot:
        notes.append(f"1h RSI {rsi1:.0f}: overbought, chasing longs is poor value")
    if cold:
        notes.append(f"1h RSI {rsi1:.0f}: oversold, chasing shorts is poor value")
    pull = f" toward the 1h EMA 20 ({h1.ema20:,.1f})" if h1 else ""
    if bias in ("strong up", "up"):
        act = (
            "Long bias, but wait: stretched, let it pull back" + pull
            if hot
            else "Long bias: buy pullbacks" + pull
        )
        if sup:
            act += f"; idea invalid below support {sup:,.1f}"
    elif bias in ("strong down", "down"):
        act = (
            "Short bias, but wait: stretched, let it bounce" + pull
            if cold
            else "Short bias: sell bounces" + pull
        )
        if res:
            act += f"; idea invalid above resistance {res:,.1f}"
    else:
        act = "No clear trend: stay flat"
        if sup and res:
            act += f", or trade the range {sup:,.1f} - {res:,.1f} with small size"
    if bias in ("up", "down"):
        notes.append("Timeframes disagree: use smaller size than usual")
    return act, notes


def analyze(
    symbol: str,
    bars: dict[str, list[Bar]],
    funding_pct: float | None = None,
    news: list[dict[str, Any]] | None = None,
) -> Report | None:
    frames = [f for tf, _ in TIMEFRAMES if (f := frame(tf, bars.get(tf, [])))]
    if not frames:
        return None
    weights = dict(TIMEFRAMES)
    score = sum(weights[f.tf] * f.trend for f in frames)
    max_score = sum(weights[f.tf] for f in frames)
    price = frames[0].close
    # recent range: the last day on 1h, else the last 5 days on 4h
    recent = bars.get("1h", [])[-24:] or bars.get("4h", [])[-30:]
    sup = min((b.low for b in recent), default=None)
    res = max((b.high for b in recent), default=None)
    h1 = next((f for f in frames if f.tf == "1h"), None)
    stop = 1.5 * h1.atr_pct / 100 * price if h1 else None
    bias = bias_of(score, max_score)
    act, notes = action_for(bias, h1, price, sup, res)
    if funding_pct is not None and abs(funding_pct) >= 0.03:
        side = "longs" if funding_pct > 0 else "shorts"
        notes.append(f"Funding {funding_pct:+.3f}%: {side} are crowded and paying")
    return Report(
        symbol,
        price,
        frames,
        score,
        max_score,
        bias,
        sup,
        res,
        stop,
        act,
        notes,
        funding_pct,
        news or [],
    )


async def load_report(pool: Any, symbol: str) -> Report | None:
    bars: dict[str, list[Bar]] = {}
    for tf, _ in TIMEFRAMES:
        rows = await pool.fetch(
            "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1"
            " AND resolution = $2 AND NOT is_mark ORDER BY ts DESC LIMIT 300",
            symbol,
            tf,
        )
        bars[tf] = [
            Bar(
                int(r["ts"].timestamp()),
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
                float(r["volume"] or 0),
            )
            for r in reversed(rows)
        ]
    f = await pool.fetchval(
        "SELECT rate FROM funding_rates WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", symbol
    )
    news = await pool.fetch(
        "SELECT title, link, source FROM news_items WHERE level = 'major' AND topic = 'crypto'"
        " AND published_at > now() - interval '12 hours' ORDER BY published_at DESC LIMIT 3"
    )
    return analyze(symbol, bars, float(f) if f is not None else None, [dict(r) for r in news])
