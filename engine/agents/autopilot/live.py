"""The autopilot's live desk: how a LIVE book trades with real orders.

The autopilot holds no keys and never calls Delta. Everything here is an order intent
(origin "autopilot") that goes Risk -> Execution like every other order, so Risk's limits
(order size, leverage, daily loss), the kill switch and the testnet / production setting apply
as always:
  - entry: a market order with its bracket stop-loss and take-profit (the designed plan);
  - break-even, trailing and the trend lock: a MODIFY of that stop-loss order (like the global
    trailing stop does), only ever towards profit;
  - time stop and the trend cut: a CLOSE_POSITION;
  - the stop and target themselves are Delta's bracket orders: they work even if the platform
    is down.
A live book only opens when the symbol has no position and no working entry order (Delta nets
positions per symbol, so the trade stays the autopilot's alone), and never while the kill
switch is on. Going live needs the owner's step-up and a book that passed its readiness checks
(API: PUT /autopilot/{symbol}); four losses in a row put a live book back to paper.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from engine.common.bus import RedisBus
from engine.common.trading.closes import retry_failed_close
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.models import Action, OrderIntent, OrderKind
from engine.common.trading.streams import submit_intent

log = logging.getLogger("autopilot.live")
ORIGIN = "autopilot"
ACTOR = "agent:autopilot"


@dataclass
class Status:
    state: str  # pending | refused | open | flat
    reason: str = ""
    entry: float | None = None  # the actual fill price (open)
    exit: float | None = None  # the last exit fill price (flat)


class LiveDesk:
    def __init__(self, pool: Any, bus: RedisBus, origin: str = ORIGIN, actor: str = ACTOR) -> None:
        self.pool, self.bus = pool, bus
        self.origin, self.actor = origin, actor  # Jarvis's live book uses its own (jarvis)

    async def why_not(self, sym: str) -> str | None:
        """Why a live entry cannot be sent now (None: it can)."""
        if (await get_kill_state(self.pool)).active:
            return "the kill switch is on"
        if await self.pool.fetchval("SELECT 1 FROM positions WHERE symbol = $1 AND size <> 0", sym):
            return "the symbol already has a position (yours or the bot's)"
        if await self.pool.fetchval(
            "SELECT 1 FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
            " AND stop_order_type IS NULL AND NOT coalesce(reduce_only, false)",
            sym,
        ):
            return "an entry order is working on the symbol"
        return None

    async def open(
        self,
        sym: str,
        side: str,
        size: int,
        price: Decimal,
        stop: Decimal,
        tp: Decimal,
        ref: str,
        risk_usd: Decimal,
        trail: str,
    ) -> Any:
        """Send the entry (market + bracket) and record the trade (mode 'live')."""
        intent = OrderIntent.create(
            self.origin,
            Action.PLACE,
            sym,
            idempotency_key=f"{ref}:entry",
            side=side,
            size=size,
            kind=OrderKind.MARKET,
            bracket_stop_loss_price=stop,
            bracket_take_profit_price=tp,
        )
        # the stored intent: after a retry it is the first one, not the one just built
        rec, _ = await submit_intent(self.pool, self.bus, intent, actor=self.actor)
        return await self.pool.fetchrow(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, intent_id, entry_kind, trail, runner_managed)"
            " VALUES ('live', $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'market', $11::jsonb, TRUE)"
            " ON CONFLICT DO NOTHING RETURNING *",
            self.origin, sym, side, size, price, stop, tp, risk_usd, ref, rec.intent.id, trail,
        )  # fmt: skip

    async def status(self, t: Any) -> Status:
        it = await self.pool.fetchrow(
            "SELECT status, reject_reason, error, client_order_id FROM order_intents WHERE id = $1",
            t["intent_id"],
        )
        if it is None:
            return Status("pending")
        if it["status"] in ("rejected", "failed"):
            return Status("refused", str(it["reject_reason"] or it["error"] or "refused")[:300])
        if it["status"] != "done":
            return Status("pending")
        entry = await self.pool.fetchval(
            "SELECT sum(price * size) / nullif(sum(size), 0) FROM fills WHERE client_order_id = $1",
            it["client_order_id"],
        )
        if entry is None:
            return Status("pending")
        if await self.pool.fetchval(
            "SELECT 1 FROM positions WHERE symbol = $1 AND size <> 0", t["symbol"]
        ):
            return Status("open", entry=float(entry))
        since = await self.pool.fetchval(
            "SELECT min(ts) FROM fills WHERE client_order_id = $1", it["client_order_id"]
        )
        exit_side = "sell" if t["side"] == "buy" else "buy"
        px = await self.pool.fetchval(
            "SELECT price FROM fills WHERE symbol = $1 AND side = $2 AND ts >= $3"
            " ORDER BY ts DESC, fill_id DESC LIMIT 1",
            t["symbol"],
            exit_side,
            since or datetime.now(UTC),
        )
        if px is None:
            return Status("pending")  # flat but the exit fill is not recorded yet
        return Status("flat", entry=float(entry), exit=float(px))

    async def move_stop(self, t: Any, new_stop: Decimal) -> bool:
        """Move the position's stop-loss order on Delta (MODIFY through Risk -> Execution)."""
        row = await self.pool.fetchrow(
            "SELECT id, stop_price FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
            " AND stop_order_type = 'stop_loss_order' AND stop_price IS NOT NULL"
            " ORDER BY created_at DESC LIMIT 1",
            t["symbol"],
        )
        if row is None:
            log.warning("no stop order to move", extra={"symbol": t["symbol"]})
            return False
        better = (new_stop - Decimal(row["stop_price"])) * (1 if t["side"] == "buy" else -1)
        if better <= 0:
            return False  # a stop only ever moves towards profit
        intent = OrderIntent.create(
            self.origin,
            Action.MODIFY,
            t["symbol"],
            idempotency_key=f"{self.origin}:{t['id']}:stop:{new_stop}",
            order_id=int(row["id"]),
            stop_price=new_stop,
        )
        await submit_intent(self.pool, self.bus, intent, actor=self.actor)
        return True

    async def close(self, t: Any, why: str) -> None:
        """Close the position at market (time stop, trend cut)."""
        intent = OrderIntent.create(
            self.origin,
            Action.CLOSE_POSITION,
            t["symbol"],
            idempotency_key=f"{self.origin}:{t['id']}:close",
        )
        await submit_intent(self.pool, self.bus, intent, actor=self.actor)
        log.info("live close", extra={"symbol": t["symbol"], "why": why})

    async def retry_close(self, t: Any) -> str:
        """While a close is asked for and the position is still there: send a refused close
        again (3 times, then a critical alert)."""
        return await retry_failed_close(
            self.pool, self.bus, origin=self.origin, actor=self.actor, symbol=t["symbol"],
            key=f"{self.origin}:{t['id']}:close", who=f"{self.origin}:{t['id']}",
        )  # fmt: skip
