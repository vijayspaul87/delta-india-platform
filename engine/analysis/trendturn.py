"""The reversal notice: the 4h trend turned against a STRONG trade that is still running (owner,
2026-12-31). One notice per trade, to the phone and Mattermost; the chart's top box and Jarvis say
the same for as long as it is true.

It closes, opens and changes nothing. Leaving at the turn, or switching sides, was tested and made
less than letting the stop do its work (docs/strategies/strong_4h.md section 7). Judged on closed 4h
candles with the trend rule of the report (price, EMA 20, EMA 50 in order), so one spike inside a
candle says nothing."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import strongsignals
from engine.analysis.trend import frame
from engine.common.trading.livepnl import NAMES
from engine.strategies.ta import Bar

log = logging.getLogger(__name__)

KIND = "strong.turned"  # not "signal.": it is no trade idea, so "STRONG only" never holds it
CANDLE = timedelta(hours=4)
KEEP_S = 90 * 86400


async def closed_4h(pool: Any, symbol: str, now: datetime) -> tuple[int, int, float] | None:
    """(trend +1 / 0 / -1, when that candle closed, its close) of the last closed 4h candle."""
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close FROM candles WHERE symbol = $1 AND resolution = '4h'"
        " AND NOT is_mark AND ts <= $2 ORDER BY ts DESC LIMIT 300",
        symbol, now - CANDLE,
    )  # fmt: skip
    if not rows or now - rows[0]["ts"] > 3 * CANDLE:
        return None  # no fresh candles: say nothing rather than something old
    bars = [
        Bar(
            int(r["ts"].timestamp()),
            float(r["open"]),
            float(r["high"]),
            float(r["low"]),
            float(r["close"]),
            0.0,
        )
        for r in reversed(rows)
    ]
    f = frame("4h", bars)
    return (f.trend, int((rows[0]["ts"] + CANDLE).timestamp()), f.close) if f else None


async def turned(pool: Any, symbol: str, s: dict[str, Any], now: datetime) -> float | None:
    """The close of the 4h candle that says the trend is against this trade, else None."""
    t = await closed_4h(pool, symbol, now)
    against = -1 if s["side"] == "buy" else 1
    return t[2] if t and t[0] == against and t[1] > s["time"] else None


def alert(symbol: str, s: dict[str, Any], price: float) -> dict[str, Any]:
    name, up = NAMES.get(symbol, symbol), s["side"] == "buy"
    word, other, d = ("BUY", "SELL", 1) if up else ("SELL", "BUY", -1)
    made = (price - s["entry"]) * d
    return {
        "severity": "important", "agent": f"turned:{symbol}:{s['time']}", "symbol": symbol,
        "title": f"⚠️ {name}: the 4h trend turned {'down' if up else 'up'}, the STRONG {word} is"
        " still running",
        "body": f"STRONG {word} from {s['entry']:,.1f}: {made:+,.1f} points at {price:,.1f}."
        f" Its stop is {s['stop']:,.1f}.\n"
        "The app keeps the trade until that stop is hit: in tests, leaving at every turn made"
        " less.\n"
        f"If you are in it, you decide: keep the stop, move it closer, or close. A STRONG {other}"
        " can come once this trade has ended.",
    }  # fmt: skip


async def check(pool: Any, bus: Any, symbols: list[str], stream: str,
                now: datetime | None = None) -> list[str]:  # fmt: skip
    """Send the notice for every running STRONG the trend turned against, once each."""
    now, sent = now or datetime.now(UTC), []
    for sym in symbols:
        try:
            going = [x for x in await strongsignals.signals(pool, sym, now=now)
                     if x["status"] == "open"]  # fmt: skip
            if not going:
                continue
            price = await turned(pool, sym, going[-1], now)
            if price is None:
                continue
            key = f"{bus.prefix}strong:turned:{sym}:{going[-1]['time']}"
            if not await bus.redis.set(key, "1", nx=True, ex=KEEP_S):
                continue
            try:
                await bus.publish_json(stream, KIND, alert(sym, going[-1], price))
            except Exception:
                await bus.redis.delete(key)  # not sent: the next round tries again
                raise
            sent.append(sym)
        except Exception:
            log.exception("reversal notice failed: %s", sym)
    return sent
