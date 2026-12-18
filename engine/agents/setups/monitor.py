"""Trade monitor: watches every open position and resting order, posts to Mattermost only when
something meaningful changes (rule-based: no AI, no cost, never places orders by itself).

Per position (any origin: you, the bot, TradingView), with R = the stop-loss distance:
  +1R           "consider SL -> breakeven"   [SL -> breakeven] button
  +1.5R         "consider taking half"        [Close 50%] button
  90% to TP     "take-profit is close"
  75% to SL     "price is near your stop"
  1h trend      "the 1h trend has turned against your LONG / SHORT" (at most once an hour)
  status        every WATCH_STATUS_MIN minutes: PnL, R, distance to SL / TP, 1h / 4h trend
Per resting limit order (not reduce-only): open 20+ min and 0.5 %+ away -> [Cancel] button.

Each event is posted once per position (Redis keys with a TTL), so a restart does not repeat
them. Buttons are HMAC-signed and go through Risk like any order action (no code needed:
they only reduce risk).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from engine.analysis.trend import load_report
from engine.common.bus import RedisBus
from engine.common.mmactions import action_key, button, sign
from engine.common.trading.state import latest_mark
from engine.common.trading.streams import ALERTS

log = logging.getLogger("monitor")
D = Decimal
DAY = 24 * 3600


@dataclass
class PositionView:
    symbol: str
    long: bool
    size: int
    entry: D
    mark: D
    sl: D | None
    tp: D | None
    sl_order: int | None
    cv: D

    @property
    def d(self) -> int:
        return 1 if self.long else -1

    @property
    def risk_pts(self) -> D | None:
        return abs(self.entry - self.sl) if self.sl else None

    @property
    def r(self) -> D | None:
        """Progress in R (stop distances): +1 = one stop distance in profit."""
        rp = self.risk_pts
        return (self.mark - self.entry) * self.d / rp if rp else None

    @property
    def pnl(self) -> D:
        return (self.mark - self.entry) * self.d * self.size * self.cv

    @property
    def tp_progress(self) -> D | None:
        """0 at entry, 1 at the take-profit."""
        if not self.tp or self.tp == self.entry:
            return None
        return (self.mark - self.entry) / (self.tp - self.entry)

    @property
    def sl_at_or_past_entry(self) -> bool:
        return self.sl is not None and (self.sl - self.entry) * self.d >= 0


def events_for(p: PositionView) -> list[str]:
    """The position's current conditions (each is posted once per position)."""
    out = []
    r = p.r
    if r is not None:
        if r >= 1 and not p.sl_at_or_past_entry:
            out.append("r1")
        if r >= D("1.5"):
            out.append("r15")
        if r <= D("-0.75"):
            out.append("sl_near")
    tpp = p.tp_progress
    if tpp is not None and tpp >= D("0.9"):
        out.append("tp_near")
    return out


class TradeMonitor:
    def __init__(
        self, pool: Any, bus: RedisBus, action_url: str, status_min: int = 30, env: str = "testnet"
    ) -> None:
        self.pool = pool
        self.bus = bus
        self.action_url = action_url
        self.status_s = status_min * 60
        self.env = env  # testnet / production: every message says which account it is
        self.stats = {"checks": 0, "posted": 0}

    async def _once(self, key: str, ttl: int) -> bool:
        """True the first time this key is seen within ttl seconds."""
        return bool(await self.bus.redis.set(f"{self.bus.prefix}watch:{key}", "1", nx=True, ex=ttl))

    async def _post(self, kind: str, data: dict[str, Any]) -> None:
        self.stats["posted"] += 1
        await self.bus.publish_json(ALERTS, kind, data)

    async def positions(self) -> list[PositionView]:
        rows = await self.pool.fetch(
            "SELECT p.symbol, p.size, p.entry_price, pr.contract_value FROM positions p"
            " LEFT JOIN products pr ON pr.symbol = p.symbol WHERE p.size <> 0"
        )
        out = []
        for r in rows:
            mark = await latest_mark(self.pool, r["symbol"], datetime.now(UTC))
            if mark is None or not r["entry_price"]:
                continue
            legs = {
                x["stop_order_type"]: x
                for x in await self.pool.fetch(
                    "SELECT id, stop_order_type, stop_price FROM orders WHERE symbol = $1"
                    " AND state IN ('open', 'pending') AND stop_order_type IS NOT NULL",
                    r["symbol"],
                )
            }
            sl, tp = legs.get("stop_loss_order"), legs.get("take_profit_order")
            out.append(
                PositionView(
                    r["symbol"],
                    r["size"] > 0,
                    abs(int(r["size"])),
                    D(r["entry_price"]),
                    mark.price,
                    D(sl["stop_price"]) if sl and sl["stop_price"] else None,
                    D(tp["stop_price"]) if tp and tp["stop_price"] else None,
                    int(sl["id"]) if sl else None,
                    D(r["contract_value"]) if r["contract_value"] else D(1),
                )
            )
        return out

    async def check(self) -> None:
        self.stats["checks"] += 1
        key = await action_key(self.bus)
        for p in await self.positions():
            pid = f"{p.symbol}:{'L' if p.long else 'S'}:{p.entry}"
            side = "LONG" if p.long else "SHORT"
            who = await self.opened_by(p.symbol)
            base = {
                "symbol": p.symbol,
                "agent": f"watch:{pid}",
                "side": "buy" if p.long else "sell",
                "account": self.account(),
                "opened_by": who,
                "pnl": f"{p.pnl:.2f}",
                "r": f"{p.r:+.2f}R (profit ÷ the risk to the stop)" if p.r is not None else None,
            }
            for ev in events_for(p):
                if not await self._once(f"{pid}:{ev}", DAY):
                    continue
                if ev == "r1":
                    acts = []
                    if p.sl_order:
                        acts = [
                            button(
                                "SL -> breakeven",
                                self.action_url,
                                sign(
                                    key,
                                    {
                                        "a": "breakeven",
                                        "symbol": p.symbol,
                                        "order_id": p.sl_order,
                                        "price": format(p.entry, "f"),
                                    },
                                    3600,
                                ),
                                "primary",
                            )
                        ]
                    await self._post(
                        "watch.progress",
                        {
                            **base,
                            "severity": "info",
                            "title": f"{self.label(p)} {side} +1R: consider the stop to breakeven",
                            "entry": str(p.entry),
                            "mm_actions": acts,
                        },
                    )
                elif ev == "r15":
                    # one contract cannot be halved (it would close it all): no Close 50 %
                    half = p.size >= 2
                    await self._post(
                        "watch.progress",
                        {
                            **base,
                            "severity": "info",
                            "title": f"{self.label(p)} {side} +1.5R: "
                            + ("consider taking half" if half else "consider taking profit"),
                            "mm_actions": [
                                button(
                                    "Close 50%",
                                    self.action_url,
                                    sign(
                                        key, {"a": "close", "symbol": p.symbol, "percent": 50}, 3600
                                    ),
                                )
                            ]
                            if half
                            else [],
                        },
                    )
                elif ev == "tp_near":
                    await self._post(
                        "watch.progress",
                        {
                            **base,
                            "severity": "info",
                            "title": f"{self.label(p)} {side}: take-profit is close ({p.tp})",
                        },
                    )
                elif ev == "sl_near":
                    await self._post(
                        "watch.warn",
                        {
                            **base,
                            "severity": "important",
                            "title": f"{self.label(p)} {side}: price is near your stop ({p.sl})",
                            "mm_actions": [
                                button(
                                    f"Close {p.symbol}",
                                    self.action_url,
                                    sign(key, {"a": "close", "symbol": p.symbol}, 3600),
                                    "danger",
                                )
                            ],
                        },
                    )
            await self._trend(p, pid, side, base)
            if self.status_s and await self._once(f"{pid}:status", self.status_s):
                await self._status(p, side, base)
        await self._orders(key)

    def account(self) -> str:
        """Every watched position is a real Delta position: say which account."""
        if self.env == "production":
            return "LIVE · real money (Delta production)"
        return "LIVE · Delta testnet (test money)"

    async def opened_by(self, symbol: str) -> str:
        row = await self.pool.fetchrow(
            "SELECT strategy FROM bot_trades WHERE symbol = $1 AND mode = 'live'"
            " AND closed_at IS NULL ORDER BY opened_at DESC LIMIT 1",
            symbol,
        )
        if row is None:
            return "you (manual order)"
        name = str(row["strategy"])
        return "Autopilot" if name == "autopilot" else f"bot strategy '{name}'"

    def tag(self) -> str:
        return "LIVE REAL" if self.env == "production" else "LIVE TESTNET"

    def label(self, p: PositionView) -> str:
        return f"{self.tag()} {p.symbol}"

    async def _trend(self, p: PositionView, pid: str, side: str, base: dict[str, Any]) -> None:
        rep = await load_report(self.pool, p.symbol)
        h1 = next((f for f in rep.frames if f.tf == "1h"), None) if rep else None
        if h1 and h1.trend == -p.d and await self._once(f"{pid}:trend1h", 3600):
            await self._post(
                "watch.warn",
                {
                    **base,
                    "severity": "important",
                    "title": f"{self.label(p)}: the 1h trend has turned against your {side}",
                    "close": f"{h1.close:,.1f}",
                    "ema20": f"{h1.ema20:,.1f}",
                },
            )

    async def _status(self, p: PositionView, side: str, base: dict[str, Any]) -> None:
        to_sl = f"{abs(p.mark - p.sl):,.1f} pts" if p.sl else "no stop!"
        to_tp = f"{abs(p.tp - p.mark):,.1f} pts" if p.tp else "no target"
        await self._post(
            "watch.status",
            {
                **base,
                "severity": "info",
                "title": f"{self.label(p)} {side} {p.size}: {'+' if p.pnl >= 0 else '-'}"
                f"${abs(p.pnl):.2f}",
                "price": f"{p.mark:,.1f}",
                "to_stop": to_sl,
                "to_target": to_tp,
            },
        )

    async def _orders(self, key: bytes) -> None:
        rows = await self.pool.fetch(
            "SELECT id, symbol, side, limit_price, created_at FROM orders WHERE state = 'open'"
            " AND order_type = 'limit_order' AND NOT coalesce(reduce_only, false)"
            " AND stop_order_type IS NULL AND created_at < now() - interval '20 minutes'"
        )
        for o in rows:
            mark = await latest_mark(self.pool, o["symbol"], datetime.now(UTC))
            if mark is None or not o["limit_price"]:
                continue
            away = abs(mark.price - D(o["limit_price"])) / mark.price * 100
            if away < D("0.5") or not await self._once(f"order:{o['id']}:stale", DAY):
                continue
            mins = int((time.time() - o["created_at"].timestamp()) // 60)
            await self._post(
                "watch.order",
                {
                    "severity": "info",
                    "agent": f"watch:order:{o['id']}",
                    "symbol": o["symbol"],
                    "title": f"{o['symbol']} {o['side'].upper()} limit {o['limit_price']} resting"
                    f" {mins} min, price {away:.2f}% away",
                    "mm_actions": [
                        button(
                            "Cancel order",
                            self.action_url,
                            sign(
                                key,
                                {"a": "cancel", "symbol": o["symbol"], "order_id": int(o["id"])},
                                3600,
                            ),
                        )
                    ],
                },
            )
