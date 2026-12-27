"""Auto-trading results report for Mattermost: daily, weekly and monthly.

One table of every strategy that traded (the pullback bot and the strategies, paper and
live): trades, win rate, R per trade, total R and P&L (rupees too when a rate is set), and
the winner: the most total R (P&L breaks a tie). Same numbers as Bot -> Analysis
(engine/analysis/paper.py). Sent by the alerts agent at the daily summary time: the day
every day, the week on ALERT_WEEKLY_REPORT_DAY, the month on the 1st (the month before).
`/bot report [day|week|month]` sends it now.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.analysis.paper import stats
from engine.common.fx import inr, usd_inr

PERIODS = ("day", "week", "month")
NAMES = {"day": "Daily", "week": "Weekly", "month": "Monthly"}


def window(period: str, now: datetime) -> tuple[datetime, datetime, str]:
    """(since, until, label). Day / week: the 24 h / 7 days up to now; month: the calendar
    month before `now`'s month (or the month so far on demand mid-month: see month_to_date)."""
    if period == "day":
        return now - timedelta(days=1), now, "last 24 hours"
    if period == "week":
        return now - timedelta(days=7), now, "last 7 days"
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev = (first - timedelta(days=1)).replace(day=1)
    return prev, first, prev.strftime("%B %Y")


def month_to_date(now: datetime) -> tuple[datetime, datetime, str]:
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first, now, f"{now.strftime('%B %Y')} so far"


def rows_for(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for t in trades:
        groups.setdefault((t["strategy"], t["mode"]), []).append(t)
    out = []
    for (strategy, mode), ts in groups.items():
        s = stats(ts)
        out.append({"strategy": strategy, "mode": mode, **{k: s[k] for k in (
            "trades", "win_rate", "avg_r", "total_r", "net_usd")}})  # fmt: skip
    out.sort(key=lambda x: (-x["total_r"], -x["net_usd"]))
    return out


def _r(v: float | None) -> str:
    return "—" if v is None else f"{v:+.2f}R"


def _usd(v: float, rate: Decimal | None) -> str:
    s = f"{'+' if v >= 0 else '-'}${abs(v):,.2f}"
    r = inr(Decimal(str(v)), rate, signed=True) if rate else ""
    return f"{s} ({r})" if r else s


def table(rows: list[dict[str, Any]], rate: Decimal | None) -> str:
    head = "| | Strategy | Mode | Trades | Win | R / trade | Total R | P&L |\n"
    head += "|---|---|---|---:|---:|---:|---:|---:|\n"
    lines = []
    for i, x in enumerate(rows):
        medal = ":trophy:" if i == 0 and x["total_r"] > 0 else ""
        lines.append(
            f"| {medal} | {x['strategy']} | {x['mode'].upper()} | {x['trades']} |"
            f" {x['win_rate'] if x['win_rate'] is not None else '—'}% | {_r(x['avg_r'])} |"
            f" **{_r(x['total_r'])}** | {_usd(x['net_usd'], rate)} |"
        )
    return head + "\n".join(lines)


def winner_line(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No closed bot trades in this period."
    w = rows[0]
    if w["total_r"] <= 0:
        return (
            f"No winner: every strategy lost or broke even. Least bad: **{w['strategy']}**"
            f" ({w['mode']}) {_r(w['total_r'])}."
        )
    return (
        f":trophy: Winner: **{w['strategy']}** ({w['mode']}) {_r(w['total_r'])} over"
        f" {w['trades']} trade{'s' if w['trades'] != 1 else ''}, {_r(w['avg_r'])} per trade."
    )


async def build_bot_report(
    pool: Any, period: str, now: datetime, *, to_date: bool = False
) -> tuple[str, str, dict[str, Any]]:
    since, until, label = month_to_date(now) if to_date else window(period, now)
    trades = [
        dict(r)
        for r in await pool.fetch(
            "SELECT strategy, mode, result, pnl_usd, fees_usd, risk_usd, opened_at, filled_at,"
            " closed_at FROM bot_trades_shown WHERE closed_at >= $1 AND closed_at < $2"
            " AND result NOT IN ('refused', 'cancelled') AND pnl_usd IS NOT NULL",
            since,
            until,
        )
    ]
    rows = rows_for(trades)
    rate = await usd_inr(pool)
    total = stats(trades)
    by_mode = {m: stats([t for t in trades if t["mode"] == m]) for m in ("paper", "live")}
    title = f"{NAMES[period]} auto-trading report ({label})"
    payload = {
        "period": period,
        "label": label,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "rows": rows,
        "table": table(rows, rate) if rows else "",
        "winner": winner_line(rows),
        "totals": " · ".join(
            f"{m.upper()} {s['trades']} trades {_r(s['total_r'] if s['trades'] else None)}"
            f" {_usd(s['net_usd'], rate)}"
            for m, s in by_mode.items()
            if s["trades"]
        ),
        "trades": total["trades"],
    }
    body = f"{payload['winner']}\n{payload['totals']}"
    return title, body, payload
