"""The quality book: the few paper strategies that held up on prices they were not tuned on, as one
book with one position per symbol at a time.

It is a selection of the paper trades already in bot_trades, not a second ledger: in the order they
filled, a member's trade counts when no counted trade is open on that symbol. So nothing is traded
or added up twice, and the past is measured by the same rule. Results are R after fees.

The members are the bots under test (registry KEPT; owner, 2026-12-26: few things, tested well).
They earned on bitcoin 2020 to 2023; none is proven (docs/strategies/old_years.md and
tuning_2020_2026.md). MTF trend and Club, the first members, did not hold there and were stopped.
Each member carries the worst-drop check (worstdrop.py). The STRONG alerts keep their own record
beside it (WATCHED).

No daily quota: no setup means no trade. Read-only, rules only, no AI.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import paperquality, worstdrop
from engine.common import jsonx
from engine.strategies.registry import KEPT, strategy_name

MEMBERS = KEPT
WATCHED = ("conviction_4h", "conviction_calm")  # their own paper records, shown beside the book
MIN_TRADES = 30  # fewer say nothing yet
NOT_A_TRADE = ("refused", "cancelled", "expired")


def select(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """(the trades the book takes, how many it left out because it was already in the symbol).
    `rows`: filled trades, any order."""
    taken: list[dict[str, Any]] = []
    busy: dict[str, datetime | None] = {}  # symbol -> when the counted trade closed (None = open)
    left = 0
    for t in sorted(rows, key=lambda r: (r["filled_at"], r["id"])):
        if t["symbol"] in busy:
            until = busy[t["symbol"]]
            if until is None or t["filled_at"] < until:
                left += 1
                continue
        busy[t["symbol"]] = t["closed_at"]
        taken.append(t)
    return taken, left


def stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rs = [float(t["r_mult"]) for t in rows if t["closed_at"] and t["r_mult"] is not None]
    n = len(rs)
    return {
        "trades": n,
        "wins": sum(1 for r in rs if r > 0),
        "total_r": round(sum(rs), 2),
        "avg_r": round(sum(rs) / n, 3) if n else None,
    }


async def _trades(pool: Any, names: tuple[str, ...], since: datetime) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT id, strategy, symbol, side, entry, exit_price, stop_loss, take_profit, filled_at,"
        " closed_at, result, r_mult, pnl_usd FROM bot_trades_shown WHERE mode = 'paper'"
        " AND strategy = ANY($1::text[]) AND filled_at IS NOT NULL"
        " AND (closed_at IS NULL OR closed_at >= $2)"
        " AND (result IS NULL OR NOT (result = ANY($3::text[])))",
        list(names), since, list(NOT_A_TRADE),
    )  # fmt: skip
    return [dict(r) for r in rows]


async def members(pool: Any) -> list[dict[str, Any]]:
    """Each member, whether it is trading on paper now, and its last skipped signal (a day)."""
    rows = {
        r["name"]: r
        for r in await pool.fetch(
            "SELECT name, state, paused FROM strategies WHERE name = ANY($1::text[])",
            [*MEMBERS, *WATCHED],
        )
    }
    only = paperquality.BEST if await paperquality.enabled(pool) else (*MEMBERS, *WATCHED)
    out = []
    for n in (*MEMBERS, *WATCHED):
        r = rows.get(n)
        on = r is not None and r["state"] == "paper" and not r["paused"]
        if on and n not in only:
            on, why = False, "waiting: quality trades only"
        elif on:
            why = ""
        elif r is None:
            why = "not set up"
        else:
            why = "paused" if r["paused"] else f"in the {r['state'].replace('_', ' ')} state"
        out.append({"strategy": n, "name": strategy_name(n), "on": on, "why_off": why,
                    "in_book": n in MEMBERS})  # fmt: skip
    return out


async def drop_check(pool: Any, name: str) -> dict[str, Any] | None:
    """The worst-drop check on all its closed paper trades, whatever the period shown."""
    rows = await pool.fetch(
        "SELECT r_mult FROM bot_trades WHERE mode = 'paper' AND strategy = $1"
        " AND r_mult IS NOT NULL AND filled_at IS NOT NULL AND closed_at IS NOT NULL"
        " AND NOT (coalesce(result, '') = ANY($2::text[])) ORDER BY closed_at",
        name, list(NOT_A_TRADE),
    )  # fmt: skip
    return worstdrop.check(name, [float(r["r_mult"]) for r in rows])


async def board(pool: Any, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    """The book over `days`: totals, trades (newest first), its members and the watched ones."""
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    # read a month further back: a trade closed before `since` may still have blocked another
    rows = await _trades(pool, MEMBERS, since - timedelta(days=30))
    taken, _ = select(rows)
    taken = [t for t in taken if t["closed_at"] is None or t["closed_at"] >= since]
    mem = await members(pool)
    for m in mem:
        src = taken if m["in_book"] else await _trades(pool, (m["strategy"],), since)
        m.update(stats([t for t in src if t["strategy"] == m["strategy"]]))
        m["check"] = await drop_check(pool, m["strategy"])
    s = stats(taken)
    return {
        "days": days,
        **s,
        "min_trades": MIN_TRADES,
        "per_week": round(sum(1 for t in taken if t["filled_at"] >= since) * 7 / days, 1),
        "open": sum(1 for t in taken if t["closed_at"] is None),
        "members": mem,
        "list": [
            {**t, "name": strategy_name(t["strategy"])}
            for t in sorted(taken, key=lambda t: t["filled_at"], reverse=True)
        ],
    }


async def why_none(pool: Any, start: datetime, end: datetime) -> str:
    """Why the book opened nothing between two times, in words."""
    bits = []
    for m in await members(pool):
        if not m["in_book"]:
            continue
        if not m["on"]:
            bits.append(f"{m['name']} is {m['why_off']}")
            continue
        r = await pool.fetchrow(
            "SELECT detail FROM strategy_events WHERE name = $1 AND kind = 'skip' AND ts >= $2"
            " AND ts < $3 ORDER BY ts DESC LIMIT 1",
            m["strategy"], start, end,
        )  # fmt: skip
        why = jsonx.loads(r["detail"]).get("why") if r else None
        bits.append(f"{m['name']} skipped a signal ({why})" if why else f"{m['name']}: no setup")
    return "; ".join(bits)


async def day_line(pool: Any, start: datetime, end: datetime) -> str:
    """One line for the morning card: what the book did in one day."""
    taken, _ = select(await _trades(pool, MEMBERS, start - timedelta(days=30)))
    opened = [t for t in taken if start <= t["filled_at"] < end]
    closed = [t for t in taken if t["closed_at"] and start <= t["closed_at"] < end]
    if not opened and not closed:
        return f"Quality book (paper): no trade. {await why_none(pool, start, end)}."
    s = stats(closed)
    res = f", {len(closed)} closed for {s['total_r']:+.2f}R after fees" if closed else ""
    return f"Quality book (paper): {len(opened)} opened{res}."


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    avg = f", {b['avg_r']:+.2f}R a trade" if b["avg_r"] is not None else ""
    lines = [
        f"Quality book (paper), last {b['days']} days: {b['trades']} closed trades,"
        f" {b['wins']} won, {b['total_r']:+.2f}R after fees{avg}; {b['open']} open;"
        f" {b['per_week']} trades a week."
    ]
    if b["trades"] < b["min_trades"]:
        lines.append(f"Too few to judge: wait for {b['min_trades']}.")
    for m in b["members"]:
        lines.append(
            f"- {m['name']}{'' if m['in_book'] else ' (watched, not in the book)'}:"
            f" {'trading on paper' if m['on'] else m['why_off']}, {m['trades']} trades,"
            f" {m['total_r']:+.2f}R" + (f"; {worstdrop.line(m['check'])}" if m["check"] else "")
        )
    for t in b["list"][:8]:
        r = f"{float(t['r_mult']):+.2f}R" if t["closed_at"] and t["r_mult"] is not None else "open"
        lines.append(
            f"  {t['filled_at']:%d %b %H:%M} UTC {t['symbol']} {t['side']} {t['name']}: {r}"
        )
    return "\n".join(lines)
