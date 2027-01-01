"""The chart watch: rules on stored candles, no AI. Once a minute it looks for what is worth a
thought and hands it to Jarvis (not to the alerts stream, so Mattermost only sees Jarvis's
verdict, not every touch):

- chart.move: gold moved >= JARVIS_GOLD_MOVE_PCT in 15 min (bitcoin has btc.move from the
  news agent: its own trigger, the same kind of answer).
- chart.level: the price is inside a STRONG key level's zone (+- JARVIS_LEVEL_PAD_PCT); once
  per level per LEVEL_QUIET_H.
- chart.regime: a symbol's regime zone changed (checked hourly; UNKNOWN never counts).

The owner's own positions (opened by hand: in the app, on Delta, from TradingView; not a bot,
a strategy or Jarvis's own book), each checked every minute:
- position.nostop: no stop-loss order working POS_NOSTOP_GRACE_S after it opened;
- position.near_stop: the price has used NEAR_STOP of the way from the entry to the stop;
- position.near_target: the price has covered NEAR_TARGET of the way to the take-profit.
Once per position per POS_QUIET_S each. (A new position itself comes as position.opened from
the alerts agent.) Jarvis turns each into a short spoken-style heads-up for the owner.

Each event then passes the usual trigger cooldown and the daily budget.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from engine.analysis import keylevels as L
from engine.jarvis import desk

SYMBOLS = ("BTCUSD", "XAUTUSD")
MOVE_SYMBOLS = ("XAUTUSD",)
MOVE_MIN = 15
LEVEL_QUIET_H = 6
REGIME_EVERY_S = 3600
NAMES = {"BTCUSD": "Bitcoin", "XAUTUSD": "Gold"}
POS_NOSTOP_GRACE_S = 120
POS_QUIET_S = 3600
NEAR_STOP = 0.75  # of the way from the entry to the stop
NEAR_TARGET = 0.8  # of the way from the entry to the target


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


def position_flags(
    long: bool, entry: float, price: float, stop: float | None, target: float | None
) -> list[str]:
    """Which heads-ups a position needs now (pure): nostop / near_stop / near_target."""
    d = 1 if long else -1
    out = []
    if stop is None:
        out.append("nostop")
    elif (entry - stop) * d > 0:  # a real stop on the loss side
        used = (entry - price) * d / ((entry - stop) * d)
        if used >= NEAR_STOP:
            out.append("near_stop")
    if target is not None and (target - entry) * d > 0:
        done = (price - entry) * d / ((target - entry) * d)
        if done >= NEAR_TARGET:
            out.append("near_target")
    return out


def name(sym: str) -> str:
    return NAMES.get(sym, sym)


async def held_by_bot(pool: Any, symbol: str) -> bool:
    """A bot, a strategy or Jarvis's own live book holds this symbol's position."""
    return bool(
        await pool.fetchval(
            "SELECT 1 FROM bot_trades WHERE symbol = $1 AND mode = 'live' AND closed_at IS NULL",
            symbol,
        )
    ) or bool(
        await pool.fetchval(
            "SELECT 1 FROM strategy_state WHERE state->>'symbol' = $1"
            " AND state->>'phase' IN ('entry', 'open', 'closing')"
            " AND NOT coalesce((state->>'paper')::boolean, false)",
            symbol,
        )
    )


async def owner_positions(pool: Any) -> list[dict[str, Any]]:
    """The owner's own open positions with their working stop / take-profit orders and price."""
    out = []
    for r in await pool.fetch(
        "SELECT symbol, size, entry_price, mark_price, updated_at FROM positions"
        " WHERE size <> 0 ORDER BY symbol"
    ):
        sym = r["symbol"]
        if await held_by_bot(pool, sym):
            continue
        long = r["size"] > 0
        orders = await pool.fetch(
            "SELECT stop_order_type, stop_price, limit_price, created_at FROM orders"
            " WHERE symbol = $1 AND state IN ('open', 'pending')"
            " AND stop_order_type IN ('stop_loss_order', 'take_profit_order')"
            " ORDER BY created_at DESC",
            sym,
        )
        sl = next((o for o in orders if o["stop_order_type"] == "stop_loss_order"), None)
        tp = next((o for o in orders if o["stop_order_type"] == "take_profit_order"), None)
        tp_px = (tp["stop_price"] or tp["limit_price"]) if tp else None
        if tp is None:  # a plain reduce-only limit on the profit side counts as a target
            lim = await pool.fetchval(
                "SELECT limit_price FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
                " AND coalesce(reduce_only, false) AND stop_order_type IS NULL"
                " AND limit_price IS NOT NULL AND side = $2 ORDER BY created_at DESC LIMIT 1",
                sym, "sell" if long else "buy",
            )  # fmt: skip
            tp_px = lim
        closes = await closes_1m(pool, sym, 10)
        price = closes[-1] if closes else (float(r["mark_price"]) if r["mark_price"] else None)
        out.append({
            "symbol": sym, "long": long, "size": float(r["size"]),
            "entry": float(r["entry_price"]) if r["entry_price"] else None, "price": price,
            "stop": float(sl["stop_price"]) if sl and sl["stop_price"] else None,
            "target": float(tp_px) if tp_px else None, "since": r["updated_at"],
        })  # fmt: skip
    return out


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
        out += await self.positions(now)
        return out

    async def positions(self, now: float) -> list[Event]:
        """Heads-ups on the owner's own positions (see the module notes)."""
        out: list[Event] = []
        for p in await owner_positions(self.pool):
            if p["entry"] is None or p["price"] is None:
                continue
            sym, side = p["symbol"], "long" if p["long"] else "short"
            ident = f"{sym}:{side}:{p['entry']:g}"
            first = f"{self.prefix}jarvis:watch:posfirst:{ident}"
            await self.redis.set(first, str(int(now)), nx=True, ex=7 * 86400)
            seen = await self.redis.get(first)
            age = now - float(seen.decode() if isinstance(seen, bytes) else seen or now)
            for flag in position_flags(p["long"], p["entry"], p["price"], p["stop"], p["target"]):
                if flag == "nostop" and age < POS_NOSTOP_GRACE_S:
                    continue
                if not await self._once(f"pos:{flag}:{ident}", POS_QUIET_S):
                    continue
                what = {
                    "nostop": "has NO stop-loss",
                    "near_stop": "is close to its stop",
                    "near_target": "is close to its target",
                }[flag]
                out.append(Event(f"position.{flag}", {
                    "title": f"Your {name(sym)} {side} {what}", "symbol": sym, "side": side,
                    "size": p["size"], "entry": p["entry"], "price": p["price"],
                    "stop": p["stop"] if p["stop"] is not None else "none",
                    "target": p["target"] if p["target"] is not None else "none",
                }))  # fmt: skip
        return out
