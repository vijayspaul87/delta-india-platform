"""P&L on the locked phone: one quiet Web Push notification that replaces itself.

Opt-in per device (push_subscriptions.pnl_ticker, Settings > Alerts): 'sign' shows only
in profit / in loss per position, 'amounts' shows the dollars. While positions are open the
Alert agent sends one every EVERY_S seconds, also when it reads the same (some phones take it
off the lock screen at every unlock, only a new one brings it back); when the last
position closes it sends one "Flat" line and goes quiet. Same tag ("pnl") so each update
replaces the last one, silent, short TTL (an old P&L is never delivered late). High urgency: a
locked, idle phone may hold back anything less until the TTL is over, so it would never show.
Read-only: it never touches orders.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

EVERY_S = 300
FLAT = "Flat: no open positions"
NAMES = {"BTCUSD": "BTC", "XAUTUSD": "Gold"}
MINUS = "\u2212"  # a real minus sign reads better on the lock screen


@dataclass
class Snap:
    positions: list[tuple[str, bool, float]]  # (symbol, long, unrealized pnl)
    today: float | None  # equity change since the UTC day started


async def snapshot(pool: Any) -> Snap:
    from engine.common.trading.limits import LimitStore
    from engine.common.trading.state import equity

    rows = await pool.fetch(
        "SELECT symbol, size, coalesce(unrealized_pnl, 0) AS upnl FROM positions"
        " WHERE size <> 0 ORDER BY symbol"
    )
    asset = (await LimitStore(pool).load(None)).pnl_asset
    now_eq, day_eq = await equity(pool, asset, datetime.now(UTC))
    today = float(now_eq - day_eq) if now_eq is not None and day_eq is not None else None
    return Snap([(r["symbol"], r["size"] > 0, float(r["upnl"])) for r in rows], today)


def _usd(v: float) -> str:
    return f"{'+' if v >= 0 else MINUS}${abs(v):,.2f}"


def text(s: Snap, mode: str) -> tuple[str, str]:
    """(title, body) for the lock screen. 'sign' never shows an amount."""
    parts = []
    for sym, long, upnl in s.positions:
        side = "long" if long else "short"
        mark = _usd(upnl) if mode == "amounts" else ("▲" if upnl >= 0 else "▼")
        parts.append(f"{NAMES.get(sym, sym)} {side} {mark}")
    if s.today is not None and mode == "amounts":
        parts.append(f"Today {_usd(s.today)}")
    total = sum(p for _s, _l, p in s.positions)
    if not s.positions:
        title = FLAT
    elif mode == "amounts":
        title = f"Open P&L {_usd(total)}"
    else:
        title = "▲ In profit" if total >= 0 else "▼ In loss"
    return title, " · ".join(parts) or "TradeArena"


class Ticker:
    """Decides when to send; `send(endpoint, title, body, loud)` delivers to one device. A
    device that just chose it (nothing sent, no error yet) gets one at once, also without
    a position, so the owner sees that it works."""

    def __init__(self, every_s: float = EVERY_S, clock: Any = None) -> None:
        self.every_s = every_s
        self.clock = clock or time.monotonic
        self.last: dict[str, tuple[float, str]] = {}  # endpoint -> (sent at, text)

    async def tick(self, pool: Any, send: Any) -> int:
        rows = await pool.fetch(
            "SELECT endpoint, pnl_ticker, pnl_sent_at IS NULL AND pnl_error IS NULL AS fresh"
            " FROM push_subscriptions WHERE pnl_ticker <> 'off' ORDER BY endpoint"
        )
        if not rows:
            return 0
        s = await snapshot(pool)
        now, sent = self.clock(), 0
        for r in rows:
            ep = r["endpoint"]
            title, body = text(s, r["pnl_ticker"])
            words = f"{title}|{body}"
            at, was = self.last.get(ep, (-1e18, ""))
            if not r["fresh"]:
                if not s.positions and (not was or was.startswith(FLAT)):
                    continue  # flat and already said so (or never had anything to say)
                if s.positions and now - at < self.every_s:
                    continue
            self.last[ep] = (now, words)
            await send(ep, title, body, r["fresh"])  # asked for just now: with sound
            sent += 1
        return sent
