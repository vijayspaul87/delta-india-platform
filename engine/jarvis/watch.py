"""The chart watch: rules on stored candles, no AI. Once a minute it looks for what is worth a
thought and hands it to Jarvis (not to the alerts stream, so Mattermost only sees Jarvis's
verdict, not every touch):

- chart.move: gold moved >= JARVIS_GOLD_MOVE_PCT in 15 min (bitcoin has btc.move already).
- chart.level: the price is inside a STRONG key level's zone (+- JARVIS_LEVEL_PAD_PCT); once
  per level per LEVEL_QUIET_H.
- chart.regime: a symbol's regime zone changed (checked hourly; UNKNOWN never counts).

Each event then passes the usual trigger cooldown and the daily budget.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from engine.autopilot import levels as L
from engine.jarvis import desk

SYMBOLS = ("BTCUSD", "XAUTUSD")
MOVE_SYMBOLS = ("XAUTUSD",)
MOVE_MIN = 15
LEVEL_QUIET_H = 6
REGIME_EVERY_S = 3600
NAMES = {"BTCUSD": "Bitcoin", "XAUTUSD": "Gold"}


def move_pct(closes: list[float]) -> float | None:
    """% change from the first to the last close (None without two prices)."""
    if len(closes) < 2 or not closes[0]:
        return None
    return (closes[-1] - closes[0]) / closes[0] * 100


def level_hit(price: float, lv: list[L.Level], pad_pct: float) -> L.Level | None:
    """The strong level whose zone (widened by pad_pct) holds the price; the nearest if several."""
    pad = price * pad_pct / 100
    hits = [x for x in lv if x.strong and x.lo - pad <= price <= x.hi + pad]
    return min(hits, key=lambda x: abs(x.price - price)) if hits else None


@dataclass
class Event:
    kind: str
    data: dict[str, Any]


async def closes_1m(pool: Any, symbol: str, minutes: int) -> list[float]:
    """The last `minutes` of 1m closes: traded candles, else the mark price."""
    for mark in (False, True):
        rows = await pool.fetch(
            "SELECT close FROM candles WHERE symbol = $1 AND resolution = '1m'"
            " AND is_mark = $2 AND ts >= now() - make_interval(mins => $3) ORDER BY ts",
            symbol, mark, minutes + 1,
        )  # fmt: skip
        if len(rows) >= 2:
            return [float(r["close"]) for r in rows]
    return []


class ChartWatch:
    def __init__(self, pool: Any, redis: Any, prefix: str, settings: Any) -> None:
        self.pool, self.redis, self.prefix, self.s = pool, redis, prefix, settings
        self._last_regime = 0.0

    async def _once(self, key: str, ttl_s: int) -> bool:
        return bool(await self.redis.set(f"{self.prefix}jarvis:watch:{key}", "1", nx=True,
                                         ex=ttl_s))  # fmt: skip

    async def tick(self, now: float | None = None) -> list[Event]:
        now = time.time() if now is None else now
        out: list[Event] = []
        for sym in SYMBOLS:
            closes = await closes_1m(self.pool, sym, MOVE_MIN)
            if not closes:
                continue
            price = closes[-1]
            pct = move_pct(closes)
            lim = self.s.jarvis_gold_move_pct
            if (sym in MOVE_SYMBOLS and lim > 0 and pct is not None and abs(pct) >= lim
                    and await self._once(f"move:{sym}", 30 * 60)):  # fmt: skip
                out.append(Event("chart.move", {
                    "title": f"{NAMES[sym]} {'+' if pct > 0 else ''}{pct:.2f}% in {MOVE_MIN} min",
                    "symbol": sym, "price": price, "change_pct": round(pct, 3),
                }))  # fmt: skip
            hit = level_hit(price, await L.load(self.pool, sym), self.s.jarvis_level_pad_pct)
            if hit and await self._once(f"level:{sym}:{hit.price:.2f}", LEVEL_QUIET_H * 3600):
                side = "from below" if price < hit.price else "from above"
                out.append(Event("chart.level", {
                    "title": f"{NAMES[sym]} at a strong level {hit.price:,.2f} ({side})",
                    "symbol": sym, "price": price, "level": L.level_text(hit, ",.2f"),
                    "zone": f"{hit.lo:,.2f}-{hit.hi:,.2f}",
                }))  # fmt: skip
        if now - self._last_regime >= REGIME_EVERY_S:
            self._last_regime = now
            for sym in SYMBOLS:
                r = await desk.regime(self.pool, sym)
                if r.zone == "UNKNOWN":
                    continue
                key = f"{self.prefix}jarvis:watch:zone:{sym}"
                before = await self.redis.get(key)
                await self.redis.set(key, r.zone, ex=7 * 86400)
                before = before.decode() if isinstance(before, bytes) else before
                if before and before != r.zone:
                    out.append(Event("chart.regime", {
                        "title": f"{NAMES[sym]} regime {before} -> {r.zone} ({r.score:.0f})",
                        "symbol": sym, "from": before, "to": r.zone, "score": r.score,
                        "regime": r.text(),
                    }))  # fmt: skip
        return out
