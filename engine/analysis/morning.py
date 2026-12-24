"""The morning verdict: one card a day at 06:00 IST about the challenge, the app against you.

Yesterday's duels (the India day), what the quality book did (and why, when nothing), the running
totals of the last 30 days, one line on who is ahead and why, and at most one thing that waits for
the owner. Rules only, no AI. It reads and reports: it never places anything and never changes a
setting.

`daily` runs in the reviewer agent's loop, with or without the Claude plan; Jarvis's
`morning_verdict` tool gives the same text on demand.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

from engine.analysis import challenge

KIND = "verdict.morning"
IST = timedelta(hours=5, minutes=30)
AT_UTC = time(0, 30)  # 06:00 IST
UNTIL_UTC = time(6, 30)  # noon IST: a server that comes back later than this skips the day
MAX_DUELS = 8  # lines on the card; the rest are counted

WON = {"you": "✅ You won", "app": "❌ The app won", "tie": "🤝 Tie"}


def yesterday(now: datetime) -> tuple[datetime, datetime]:
    """Yesterday's India day as (start, end) in UTC."""
    today = (now.astimezone(UTC) + IST).replace(hour=0, minute=0, second=0, microsecond=0) - IST
    return today - timedelta(days=1), today


def _rate(s: challenge.Side) -> int:
    return round(100 * s.wins / s.trades) if s.trades else 0


def ahead(board: dict[str, Any]) -> str:
    """Who leads the last 30 days, and why, in words."""
    app, you, leader = board["app"], board["you"], board["leader"]
    if leader == "too early":
        return (
            f"Too early to say: the app has {app.trades} graded calls and you have {you.trades}"
            f" graded trades; a leader is named once both have {challenge.MIN_TRADES}."
        )
    if leader == "tie":
        return f"Level: both make {app.avg_r:+.2f}R a trade."
    a, b = (app, you) if leader == "app" else (you, app)
    head, other = ("The app is ahead", "you") if leader == "app" else ("You are ahead", "the app")
    ra, rb = _rate(a), _rate(b)
    why = (
        f"more of the trades win ({ra}% against {rb}%)"
        if ra > rb
        else f"the wins are bigger or the losses smaller, not more wins ({ra}% against {rb}%)"
    )
    return f"{head}: {a.avg_r:+.2f}R a trade against {b.avg_r:+.2f}R for {other}, because {why}."


def decision(
    cards: list[dict[str, Any]], switches: list[dict[str, Any]], changes: list[dict[str, Any]]
) -> str:
    """The one thing for the owner to decide, the most pressing first: a live suggestion (it
    expires), a missing Claude model, last night's paper change. "" when nothing waits."""
    if cards:
        c = min(cards, key=lambda x: x["expires_at"])
        return (
            f"Approve or reject the live suggestion #{c['id']}: {c['title']} (Weekly review page)."
        )
    if switches:
        s = switches[0]
        return (
            f"{s['from_model']} was not available for {s['task']}, so {s['to_model']} answered:"
            " keep your model setting or choose another in .env."
        )
    open_ = next((c for c in changes if c["can_undo"]), None)
    if open_:
        return (
            f"Keep or undo paper change #{open_['id']}: {open_['evidence']['title']}"
            " (Weekly review page; paper only)."
        )
    return ""


def text(
    day: datetime,
    duels: list[dict[str, Any]],
    board: dict[str, Any],
    decide: str,
    book: str = "",
) -> str:
    """The card's text. `day`: any moment of yesterday, India time."""
    label = f"Yesterday's duels ({day:%d %b})"
    if duels:
        n = {w: sum(1 for d in duels if d["winner"] == w) for w in WON}
        lines = [f"{label}: you won {n['you']}, the app won {n['app']}, ties {n['tie']}."]
        lines += [
            f"- {WON[d['winner']]} · {d['symbol']} {d['side'].upper()}: you"
            f" {float(d['you_r']):+.2f}R, the app {float(d['app_r']):+.1f}R"
            for d in duels[:MAX_DUELS]
        ]
        if len(duels) > MAX_DUELS:
            lines.append(f"- and {len(duels) - MAX_DUELS} more (History -> Challenge)")
    else:
        lines = [f"{label}: none (no closed trade of yours had an app call to face)."]
    if book:
        lines.append(book)
    app, you = board["app"], board["you"]
    lines += [
        f"Last 30 days: the app {app.total_r:+.1f}R over {app.trades} calls,"
        f" you {you.total_r:+.1f}R over {you.trades} trades (R before Delta's fees).",
        f"Who is ahead: {ahead(board)}",
        f"For you to decide: {decide or 'nothing today.'}",
    ]
    return "\n".join(lines)


async def build(pool: Any, now: datetime | None = None) -> str:
    """The card's text now, from the database. Reads only."""
    from engine.analysis import papertuner, qualitybook
    from engine.common import modelswitch

    start, end = yesterday(now or datetime.now(UTC))
    duels = await pool.fetch(
        "SELECT symbol, side, you_r, app_r, winner FROM challenge_duels"
        " WHERE created_at >= $1 AND created_at < $2 ORDER BY created_at, trade_key",
        start,
        end,
    )
    decide = decision(
        await papertuner.suggestions(pool),
        await modelswitch.recent(pool, days=1, limit=1),
        await papertuner.changes(pool, days=1),
    )
    return text(
        start + IST,
        [dict(d) for d in duels],
        await challenge.board(pool, 30),
        decide,
        await qualitybook.day_line(pool, start, end),
    )


async def daily(pool: Any, bus: Any, now: datetime | None = None) -> str | None:
    """Publish the card once a day, from 06:00 IST. None when it is not due or already sent."""
    from engine.common.trading.streams import ALERTS

    now = (now or datetime.now(UTC)).astimezone(UTC)
    if not AT_UTC <= now.time() < UNTIL_UTC:
        return None
    flag = f"{bus.prefix}reviewer:morning:{now:%Y-%m-%d}"
    if not await bus.redis.set(flag, "1", nx=True, ex=2 * 86400):
        return None
    try:
        note = await build(pool, now)
        await bus.publish_json(
            ALERTS,
            KIND,
            {
                "severity": "info",
                "agent": f"morning:{now:%Y-%m-%d}",
                "id": f"morning:{now:%Y-%m-%d}",
                "title": f"Morning verdict · {now + IST:%d %b}",
                "note": note,
            },
        )
    except Exception:
        await bus.redis.delete(flag)  # not sent: try again next minute
        raise
    return note
