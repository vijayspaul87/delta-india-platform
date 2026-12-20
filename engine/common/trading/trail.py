"""Trailing stops: your own positions by choice, bot trades by the global switch.

- Your own live positions (this app, a setup card, TradingView or Delta's site) trail ONLY when
  you asked: the "Trail stop" box on the order, or the switch on an open position (table
  `trail_wanted`). Their rule (`order_trail_stop`): at +order_trail_be_r R the stop goes to
  break-even plus fees, so a winner cannot turn into a loser; from +order_trail_after_r R it
  follows order_trail_atr x the ATR(14) of order_trail_minutes candles behind the best price,
  never closer than half the first risk (R = entry to the first stop), so normal noise does
  not stop it out. Never past the mark price, never backwards.
- Live bot trades and bot paper trades use the global switch and the strategies' rule: once
  `trail_after_r` R in profit, `trail_atr` x the ATR(14) of `trail_minutes` candles behind
  the best price.
- `TrailManager.check` runs every reconciliation cycle and moves the position's stop-loss
  order on Delta through Risk -> Execution (origin "trail", a MODIFY like dragging the stop
  line on the chart). Positions a strategy holds are left to the strategy runner, which trails
  them with the strategy's own settings; a live autopilot trade, to the autopilot.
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
from engine.common.trading.state import latest_mark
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


FEES = D("0.001")  # break-even covers a round trip of taker fees (0.05 % each way on Delta)
MIN_GAP_R = D("0.5")  # the trail never comes closer to the best price than half the first risk


def order_trail_stop(
    long: bool,
    entry: D,
    stop0: D,
    best: D,
    stop: D,
    atr_value: D | None,
    lim: RiskLimits,
) -> tuple[D, str] | None:
    """The new stop for a position you asked to trail, and why ("break-even" / "trail");
    None while it would not move the stop in the position's favour."""
    d = 1 if long else -1
    r = abs(entry - stop0)
    if r <= 0:
        return None
    gain = (best - entry) * d
    options: list[tuple[D, str]] = []
    if lim.order_trail_be_r > 0 and gain >= lim.order_trail_be_r * r:
        options.append((entry + d * entry * FEES, "break-even"))
    if atr_value and atr_value > 0 and gain >= lim.order_trail_after_r * r:
        gap = max(lim.order_trail_atr * atr_value, MIN_GAP_R * r)
        options.append((best - d * gap, "trail"))
    if not options:
        return None
    new, why = max(options, key=lambda o: o[0] * d)
    return (new, why) if (new - stop) * d > 0 else None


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
        held = {r["symbol"]: (1 if r["size"] > 0 else -1) for r in rows}
        await self.pool.execute(
            "DELETE FROM trail_state WHERE NOT (symbol = ANY($1::text[]))", list(held)
        )
        wanted = await self._wanted(held)
        for r in rows:
            sym = r["symbol"]
            lim = await LimitStore(self.pool).load(sym)
            if await self._strategy_holds(sym):
                continue
            if sym in wanted:  # you asked for it: your rule, whatever the global switch
                res = await self._one(r, lim, mine=True)
            elif lim.trailing_stop and await self._bot_live(sym):
                res = await self._one(r, lim, mine=False)
            else:
                continue  # your own position without "Trail stop": its stop stays where it is
            if res:
                moved.append(res)
        return moved

    async def _wanted(self, held: dict[str, int]) -> set[str]:
        """Symbols whose open position you asked to trail. A wish waits for its order to fill
        (a resting limit), and ends once that position has closed or turned around; one that
        never filled is dropped after a week."""
        out = set()
        for w in await self.pool.fetch("SELECT * FROM trail_wanted"):
            sym, side = w["symbol"], int(w["side"])
            if held.get(sym) == side:
                out.add(sym)
                if not w["seen_open"]:
                    await self.pool.execute(
                        "UPDATE trail_wanted SET seen_open = true WHERE symbol = $1", sym
                    )
            elif w["seen_open"] or w["set_at"] < datetime.now(UTC) - timedelta(days=7):
                await self.pool.execute("DELETE FROM trail_wanted WHERE symbol = $1", sym)
        return out

    async def _bot_live(self, symbol: str) -> bool:
        """A live bot trade (not the autopilot, which trails itself) holds this symbol."""
        return bool(
            await self.pool.fetchval(
                "SELECT 1 FROM bot_trades WHERE mode = 'live' AND strategy <> 'autopilot'"
                " AND symbol = $1 AND closed_at IS NULL",
                symbol,
            )
        )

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

    async def _one(self, r: Any, lim: RiskLimits, mine: bool = False) -> dict[str, Any] | None:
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
        why = "trail"
        if mine:
            a = await current_atr(self.pool, sym, lim.order_trail_minutes)
            got = order_trail_stop(long, entry, D(st["stop0"]), best, stop, a, lim)
            new, why = got if got else (None, why)
        else:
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
        mark = await latest_mark(self.pool, sym, datetime.now(UTC))
        if mark is not None and (D(mark.price) - new) * side <= (tick or 0):
            return None  # the price is already back there: Delta would refuse (or fill) it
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
                "title": f"{sym} trailing stop {stop} -> {new}"
                + (" (break-even)" if why == "break-even" else ""),
                "symbol": sym,
                "from": str(stop),
                "to": str(new),
                "best": str(best),
                "locked_r": str(round((new - entry) * side / abs(entry - D(st["stop0"])), 2)),
            },
        )
        log.info("trail", extra={"symbol": sym, "from": str(stop), "to": str(new)})
        return {"symbol": sym, "from": str(stop), "to": str(new), "why": why,
                "intent_id": str(intent.id)}  # fmt: skip
