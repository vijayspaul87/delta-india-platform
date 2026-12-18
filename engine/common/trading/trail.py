"""Trailing stop for manual and bot positions (the global switch on the Risk page).

One rule, the same as the tested strategies: once a position is `trail_after_r` R in profit
(R = entry to its first stop), its stop follows `trail_atr` x the ATR(14) of `trail_minutes`
candles behind the best price since entry. The stop only ever moves in the position's favour.

- Live positions (opened in this app, by the bot, from a setup card, TradingView or on Delta
  itself): `TrailManager.check` runs every reconciliation cycle and moves the position's
  stop-loss order on Delta through Risk -> Execution (origin "trail", a MODIFY like dragging
  the stop line on the chart). Positions a strategy holds are left to the strategy runner,
  which trails them with the strategy's own settings; a live autopilot trade, to the autopilot.
- Bot paper trades use the very same `trail_stop` on the same closed 1m candles (setups/bot.py).
- Strategies trail only while the switch is on (paper and live).

Switching it off on the Risk page needs step-up (it is a protection); on does not.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.bus import RedisBus
from engine.common.trading.limits import LimitStore, RiskLimits
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.streams import ALERTS, submit_intent
from engine.strategies.ta import Bar, atr, resample

log = logging.getLogger("trail")
D = Decimal


def trail_stop(
    long: bool,
    entry: D,
    stop0: D,
    best: D,
    stop: D,
    atr_value: D | None,
    mult: D,
    after_r: D,
) -> D | None:
    """The new stop, if the trail moves it in the position's favour; else None."""
    if not atr_value or atr_value <= 0 or mult <= 0:
        return None
    d = 1 if long else -1
    r = abs(entry - stop0)
    if r <= 0 or (best - entry) * d < after_r * r:
        return None
    new = best - d * mult * atr_value
    return new if (new - stop) * d > 0 else None


async def candles(pool: Any, symbol: str, since: datetime) -> list[Bar]:
    """Closed 1m candles (the forming one dropped), mark price when recorded."""
    mark = bool(
        await pool.fetchval(
            "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark"
            " AND ts > now() - interval '1 day' LIMIT 1",
            symbol,
        )
    )
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close FROM candles WHERE symbol = $1 AND resolution = '1m'"
        " AND is_mark = $2 AND ts >= $3 ORDER BY ts",
        symbol,
        mark,
        since,
    )
    bars = [
        Bar(int(r["ts"].timestamp()), float(r["open"]), float(r["high"]), float(r["low"]),
            float(r["close"]), 0.0)
        for r in rows
    ]  # fmt: skip
    return bars[:-1]


async def current_atr(pool: Any, symbol: str, minutes: int) -> D | None:
    """ATR(14) of closed `minutes` candles built from 1m candles."""
    since = datetime.now(UTC) - timedelta(minutes=minutes * 40)
    bars = resample(await candles(pool, symbol, since), minutes)[:-1]  # closed ones only
    if len(bars) < 15:
        return None
    v = atr(bars, 14)[-1]
    return D(str(round(v, 8))) if v == v else None


@dataclass
class TrailManager:
    pool: Any
    bus: RedisBus
    stats: dict[str, int] = field(default_factory=lambda: {"trailed": 0, "skipped": 0})

    async def check(self) -> list[dict[str, Any]]:
        moved = []
        rows = await self.pool.fetch(
            "SELECT p.symbol, p.size, p.entry_price, pr.tick_size FROM positions p"
            " LEFT JOIN products pr ON pr.symbol = p.symbol WHERE p.size <> 0"
        )
        held = {r["symbol"] for r in rows}
        await self.pool.execute(
            "DELETE FROM trail_state WHERE NOT (symbol = ANY($1::text[]))", list(held)
        )
        for r in rows:
            lim = await LimitStore(self.pool).load(r["symbol"])
            if not lim.trailing_stop or await self._strategy_holds(r["symbol"]):
                continue
            res = await self._one(r, lim)
            if res:
                moved.append(res)
        return moved

    async def _strategy_holds(self, symbol: str) -> bool:
        """A strategy or the live autopilot manages this position's stop itself."""
        return bool(
            await self.pool.fetchval(
                "SELECT 1 FROM strategy_state WHERE state->>'symbol' = $1"
                " AND state->>'phase' IN ('entry', 'open', 'closing')"
                " AND NOT coalesce((state->>'paper')::boolean, false)",
                symbol,
            )
        ) or bool(
            await self.pool.fetchval(
                "SELECT 1 FROM bot_trades WHERE strategy = 'autopilot' AND mode = 'live'"
                " AND symbol = $1 AND closed_at IS NULL",
                symbol,
            )
        )

    async def _one(self, r: Any, lim: RiskLimits) -> dict[str, Any] | None:
        sym = r["symbol"]
        long = r["size"] > 0
        stop_row = await self.pool.fetchrow(
            "SELECT id, stop_price FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
            " AND stop_order_type = 'stop_loss_order' AND stop_price IS NOT NULL"
            " ORDER BY created_at DESC LIMIT 1",
            sym,
        )
        if stop_row is None or r["entry_price"] is None:
            self.stats["skipped"] += 1
            return None  # no stop to trail yet (the position guard adds one)
        entry, stop = D(r["entry_price"]), D(stop_row["stop_price"])
        side = 1 if long else -1
        st = await self.pool.fetchrow("SELECT * FROM trail_state WHERE symbol = $1", sym)
        if st is None or st["side"] != side or D(st["entry"]) != entry:
            now = datetime.now(UTC).replace(second=0, microsecond=0)
            await self.pool.execute(
                "INSERT INTO trail_state (symbol, side, entry, stop0, best, seen)"
                " VALUES ($1,$2,$3,$4,$3,$5) ON CONFLICT (symbol) DO UPDATE SET side = $2,"
                " entry = $3, stop0 = $4, best = $3, seen = $5, asked = NULL, updated_at = now()",
                sym, side, entry, stop, now,
            )  # fmt: skip
            return None  # first sight: remember the first stop (1R) and start from here
        best, seen = D(st["best"]), st["seen"]
        for b in await candles(self.pool, sym, seen):
            best = max(best, D(str(b.high))) if long else min(best, D(str(b.low)))
            seen = datetime.fromtimestamp(b.time + 60, UTC)
        await self.pool.execute(
            "UPDATE trail_state SET best = $2, seen = $3, updated_at = now() WHERE symbol = $1",
            sym,
            best,
            seen,
        )
        a = await current_atr(self.pool, sym, lim.trail_minutes)
        new = trail_stop(long, entry, D(st["stop0"]), best, stop, a,
                         lim.trail_atr, lim.trail_after_r)  # fmt: skip
        if new is None:
            return None
        tick = D(r["tick_size"]) if r["tick_size"] else None
        if tick:
            rounding = "ROUND_FLOOR" if long else "ROUND_CEILING"
            new = (new / tick).to_integral_value(rounding=rounding) * tick
            if (new - stop) * side < tick:
                return None
        if st["asked"] is not None and (new - D(st["asked"])) * side <= 0:
            return None  # already asked for this stop (or a better one): wait for Delta
        intent = OrderIntent.create(
            "trail",
            Action.MODIFY,
            sym,
            idempotency_key=f"trail:{sym}:{stop_row['id']}:{new}",
            order_id=int(stop_row["id"]),
            stop_price=new,
        )
        await submit_intent(self.pool, self.bus, intent, actor="agent:trail")
        await self.pool.execute("UPDATE trail_state SET asked = $2 WHERE symbol = $1", sym, new)
        self.stats["trailed"] += 1
        await self.bus.publish_json(
            ALERTS,
            "trail.move",
            {
                "severity": "info",
                "title": f"{sym} trailing stop {stop} -> {new}",
                "symbol": sym,
                "from": str(stop),
                "to": str(new),
                "best": str(best),
                "locked_r": str(round((new - entry) * side / abs(entry - D(st["stop0"])), 2)),
            },
        )
        log.info("trail", extra={"symbol": sym, "from": str(stop), "to": str(new)})
        return {"symbol": sym, "from": str(stop), "to": str(new), "intent_id": str(intent.id)}
