"""P&L on the locked phone: one quiet Web Push notification that replaces itself.

Opt-in per device (push_subscriptions.pnl_ticker, Settings > Alerts): 'sign' shows only
green or red per position, 'amounts' shows the dollars, after fees (livepnl.py). The
live one, second by second and in colour, is the Android app (android/, api/routes/phones.py).
While positions are open the Alert agent sends one every EVERY_S seconds, also when it reads
the same (some phones take it off the lock screen at every unlock, only a new one brings it
back); when the last position closes it sends one "Flat" line and goes quiet. Same tag ("pnl")
so each update replaces the last one, silent, short TTL (an old P&L is never delivered late).
High urgency: a locked, idle phone may hold back anything less until the TTL is over, so it would
never show.
Read-only: it never touches orders.
"""

from __future__ import annotations

import time
from typing import Any

from engine.common.trading.livepnl import Live, live, open_rows

EVERY_S = 60
FLAT = "Flat: no open positions"
MINUS = "\u2212"  # a real minus sign reads better on the lock screen


async def snapshot(pool: Any) -> list[Live]:
    return live(await open_rows(pool))


def usd(v: float) -> str:
    return f"{'+' if v >= 0 else MINUS}${abs(v):,.2f}"


def text(ps: list[Live], mode: str) -> tuple[str, str]:
    """(title, body) for the lock screen: each symbol and its P&L after fees. A notification
    from a web page can't colour its text, so a green or red dot says it. 'sign' never shows an
    amount."""
    if not ps:
        return FLAT, "TradeArena"
    names = [f"{'🟢' if p.net >= 0 else '🔴'} {p.name}" for p in ps]
    if mode != "amounts":
        return " · ".join(names), "After fees"
    title = " · ".join(f"{n} {usd(p.net)}" for n, p in zip(names, ps, strict=True))
    total = sum(p.net for p in ps)
    return title, f"Total {usd(total)} after fees" if len(ps) > 1 else "After fees"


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
                if not s and (not was or was.startswith(FLAT)):
                    continue  # flat and already said so (or never had anything to say)
                if s and now - at < self.every_s:
                    continue
            self.last[ep] = (now, words)
            await send(ep, title, body, r["fresh"])  # asked for just now: with sound
            sent += 1
        return sent
