"""Position guard: every open position gets a stop-loss and a take-profit.

Positions opened anywhere (this app, a strategy, TradingView, or by hand on Delta's own
website / app) are checked every reconciliation cycle. A position open longer than the grace
period (so an entry's own bracket can attach after the fill) without a stop-loss and / or
take-profit order gets them as a position bracket (Delta POST /v2/orders/bracket), through
Risk -> Execution like any order (origin "guard"), and an alert says so.

Distances come from the Risk page: the per-symbol points table if set, else the stop % and
R:R, measured from the position's entry; if the price has already gone past that level, from
the mark instead; a stop never beyond the liquidation price. Switch off on the Risk page
(auto_protect_positions; switching it off needs step-up). `leave_external_positions` (Risk
page, on needs step-up) leaves out only the positions opened outside this app.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.products import Product
from engine.common.trading.brackets import _round, load_preset
from engine.common.trading.limits import LimitStore
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.risk import RISK_SLACK, position_risk
from engine.common.trading.state import equity, latest_mark, opened_outside, positions
from engine.common.trading.streams import ALERTS, submit_intent

log = logging.getLogger("guard")


def protective_prices(
    long: bool,
    entry: Decimal,
    mark: Decimal,
    dist: Decimal,
    target: Decimal,
    liquidation: Decimal | None = None,
    tick: Decimal | None = None,
) -> tuple[Decimal, Decimal, list[str]]:
    """(stop-loss, take-profit, notes) for a position; d = +1 long, -1 short."""
    d = 1 if long else -1
    notes = []
    sl = entry - d * dist
    if (mark - sl) * d <= 0:  # already past the stop level: protect from here
        sl = mark - d * dist
        notes.append("price already past the usual stop: stop placed from the current price")
    if liquidation and (sl - liquidation) * d <= 0:
        sl = liquidation + (mark - liquidation) * Decimal("0.25")
        notes.append(f"stop moved inside the liquidation price {liquidation}")
    tp = entry + d * target
    if (tp - mark) * d <= 0:  # already past the target: lock it in from here
        tp = mark + d * target
        notes.append("price already past the usual target: target placed from the current price")
    return _round(sl, tick), _round(tp, tick), notes


@dataclass
class PositionGuard:
    pool: Any
    bus: RedisBus
    grace_s: float = 30
    retry_s: float = 300
    _seen: dict[str, float] = field(default_factory=dict)  # "SYM:+1" -> first seen
    _tried: dict[str, float] = field(default_factory=dict)
    _warned: dict[str, int] = field(default_factory=dict)  # "SYM:+1" -> size warned about
    stats: dict[str, int] = field(default_factory=lambda: {"protected": 0, "skipped": 0})

    async def check(self, now: float | None = None) -> list[dict[str, Any]]:
        now = now if now is not None else datetime.now(UTC).timestamp()
        rows = await self.pool.fetch(
            "SELECT p.symbol, p.size, p.entry_price, p.liquidation_price, pr.tick_size"
            " FROM positions p LEFT JOIN products pr ON pr.symbol = p.symbol WHERE p.size <> 0"
        )
        live = {f"{r['symbol']}:{1 if r['size'] > 0 else -1}" for r in rows}
        self._seen = {k: v for k, v in self._seen.items() if k in live}
        done = []
        self._warned = {k: v for k, v in self._warned.items() if k in live}
        for r in rows:
            try:
                await self._too_big(r)
            except Exception:  # a warning never stops the protection below
                log.exception("position risk check failed", extra={"symbol": r["symbol"]})
            key = f"{r['symbol']}:{1 if r['size'] > 0 else -1}"
            first = self._seen.setdefault(key, now)
            if now - first < self.grace_s or now - self._tried.get(key, 0) < self.retry_s:
                continue
            res = await self._protect(r, key, now)
            if res:
                done.append(res)
        return done

    async def _too_big(self, r: Any) -> None:
        """An open position (whoever opened it) that would lose more than the Risk page's share
        of the account at its stop: one alert, and again each time it grows by a tenth."""
        sym, size = r["symbol"], int(r["size"])
        lim = await LimitStore(self.pool).load(sym)
        key = f"{sym}:{1 if size > 0 else -1}"
        if lim.position_risk_mode == "off" or abs(size) < self._warned.get(key, 0) * 1.1:
            return
        pos = (await positions(self.pool)).get(sym)
        eq, _ = await equity(self.pool, lim.pnl_asset, datetime.now(UTC))
        raw = await self.pool.fetchval("SELECT raw FROM products WHERE symbol = $1", sym)
        if pos is None or raw is None or not eq or eq <= 0:
            return
        product = Product.model_validate(jsonx.loads(raw) if isinstance(raw, str | bytes) else raw)
        risk = position_risk(product, pos, lim)
        most = eq * lim.max_position_risk_pct / 100
        if risk <= most * RISK_SLACK:
            return
        self._warned[key] = abs(size)
        fits = int(abs(size) * most / risk)
        share = risk / eq * 100
        await self.bus.publish_json(
            ALERTS,
            "guard.position_risk",
            {
                "severity": "critical",
                "agent": f"position_risk:{key}",
                "title": f"{sym} position is too big: it loses {share:.0f}% of your account"
                f" at its stop (your cap is {lim.max_position_risk_pct:g}%)",
                "text": (
                    f"{abs(size):,} contracts, about ${risk:,.2f} at the stop"
                    + ("" if pos.stop is not None else
                       f" (no stop-loss set: counted at {lim.default_stop_pct:g}%)")
                    + f". {fits:,} contracts would fit. Nothing was closed: cut it on Positions"
                    " if you agree."
                ),
                "symbol": sym,
                "size": size,
                "stop_loss": str(pos.stop) if pos.stop is not None else None,
            },
        )  # fmt: skip

    async def _protect(self, r: Any, key: str, now: float) -> dict[str, Any] | None:
        sym = r["symbol"]
        lim = await LimitStore(self.pool).load(sym)
        if not lim.auto_protect_positions:
            return None
        if lim.leave_external_positions and await opened_outside(
            self.pool, sym, 1 if r["size"] > 0 else -1
        ):
            return None  # opened by hand on Delta: the owner asked to leave those alone
        legs = {
            x["stop_order_type"]
            for x in await self.pool.fetch(
                "SELECT stop_order_type FROM orders WHERE symbol = $1"
                " AND state IN ('open', 'pending') AND stop_order_type IS NOT NULL",
                sym,
            )
        }
        need_sl = "stop_loss_order" not in legs
        need_tp = "take_profit_order" not in legs
        if not (need_sl or need_tp):
            return None
        mark = await latest_mark(self.pool, sym, datetime.now(UTC))
        if mark is None:
            self.stats["skipped"] += 1
            return None
        long = r["size"] > 0
        entry = Decimal(r["entry_price"] or mark.price)
        preset = await load_preset(self.pool, sym)
        if preset:
            dist, target = preset
        else:
            dist = entry * lim.default_stop_pct / 100
            target = dist * lim.reward_risk
        tick = Decimal(r["tick_size"]) if r["tick_size"] else None
        liq = Decimal(r["liquidation_price"]) if r["liquidation_price"] else None
        sl, tp, notes = protective_prices(long, entry, mark.price, dist, target, liq, tick)
        params: dict[str, Any] = {}
        if need_sl:
            params["stop_loss_price"] = sl
        if need_tp:
            params["take_profit_price"] = tp
        self._tried[key] = now
        intent = OrderIntent.create(
            "guard",
            Action.SET_POSITION_BRACKET,
            sym,
            idempotency_key=f"guard:{key}:{int(now // self.retry_s)}",
            **params,
        )
        await submit_intent(self.pool, self.bus, intent, actor="agent:guard")
        self.stats["protected"] += 1
        missing = " and ".join(
            n for n, need in (("stop-loss", need_sl), ("take-profit", need_tp)) if need
        )
        await self.bus.publish_json(
            ALERTS,
            "guard.protect",
            {
                "severity": "critical" if need_sl else "important",
                "title": f"{sym} position had no {missing}: adding it",
                "symbol": sym,
                "size": int(r["size"]),
                "entry": str(entry),
                "mark": str(mark.price),
                "stop_loss": str(sl) if need_sl else None,
                "take_profit": str(tp) if need_tp else None,
                "basis": "points table"
                if preset
                else f"{lim.default_stop_pct}% / 1:{lim.reward_risk}",
                "notes": "; ".join(notes) or None,
            },
        )
        log.warning(
            "position guard",
            extra={"symbol": sym, "params": {k: str(v) for k, v in params.items()}},
        )
        return {
            "symbol": sym,
            "intent_id": str(intent.id),
            **{k: str(v) for k, v in params.items()},
        }
