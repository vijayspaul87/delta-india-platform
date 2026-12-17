"""Price alerts: a level per symbol, fired once when the mark price crosses it.

The alerts agent calls `check_price_alerts` every few seconds; the API
(api/routes/price_alerts.py) creates and deletes them. A crossing is the previous check's mark
on one side of the level and the current mark on the other side (or on it), so a level already
passed when the alert is created only fires when price comes back through it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import asyncpg


def crossed(prev: Decimal, now: Decimal, level: Decimal) -> bool:
    """Price went from one side of `level` to the other (or onto it) between two checks."""
    return (prev < level <= now) or (prev > level >= now)


@dataclass(frozen=True)
class Fired:
    id: int
    symbol: str
    level: Decimal
    price: Decimal
    note: str
    direction: str  # "up" | "down"


async def check_price_alerts(pool: asyncpg.Pool) -> list[Fired]:
    """Compare each active alert with its symbol's latest mark: fire (switch off) the crossed
    ones, remember the mark for the rest. Returns the fired alerts."""
    rows = await pool.fetch(
        "SELECT id, symbol, price, note, last_price FROM price_alerts WHERE active ORDER BY id"
    )
    if not rows:
        return []
    marks: dict[str, Decimal] = {}
    for sym in {r["symbol"] for r in rows}:
        m = await pool.fetchval(
            "SELECT price FROM mark_prices WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", sym
        )
        if m is not None:
            marks[sym] = Decimal(m)
    fired: list[Fired] = []
    for r in rows:
        now = marks.get(r["symbol"])
        if now is None:
            continue
        prev = r["last_price"]
        level = Decimal(r["price"])
        if prev is not None and crossed(Decimal(prev), now, level):
            done = await pool.fetchval(
                "UPDATE price_alerts SET active = false, triggered_at = now(),"
                " triggered_price = $2, last_price = $2 WHERE id = $1 AND active RETURNING id",
                r["id"],
                now,
            )
            if done is not None:
                fired.append(
                    Fired(
                        r["id"],
                        r["symbol"],
                        level,
                        now,
                        r["note"],
                        "up" if now >= Decimal(prev) else "down",
                    )
                )
        elif prev is None or Decimal(prev) != now:
            await pool.execute(
                "UPDATE price_alerts SET last_price = $2 WHERE id = $1 AND active", r["id"], now
            )
    return fired
