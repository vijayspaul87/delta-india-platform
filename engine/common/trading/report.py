"""Report card for your own trades: where you make and lose money (hour, weekday, symbol, side,
with or against the 4h trend, how long you held), and fills against your plan (slippage on
entry and stop exits, fees). Pure functions; api/routes/stats.py gathers the trades.

A trade is one round trip (engine/common/trading/pnl.py) whose opening order was yours: not a
bot, the autopilot, Jarvis or a strategy. Net = realized PnL minus estimated fees (Delta's
maker / taker rates on what was traded); funding is not tracked yet.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
BOT_ORIGINS = {"bot", "autopilot", "jarvis", "trail", "partial", "guard"}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOLDS = [(15 * 60, "under 15m"), (3600, "15m-1h"), (4 * 3600, "1-4h"), (86400, "4h-1d")]
MIN_TRADES = 3  # a bucket needs this many trades before it is called good or bad


def is_own(origin: str | None) -> bool:
    """Your trade: this app, Mattermost, TradingView or Delta's own site ('external')."""
    return origin is None or (origin not in BOT_ORIGINS and not origin.startswith("strategy:"))


def hold_bucket(seconds: float) -> str:
    for limit, name in HOLDS:
        if seconds < limit:
            return name
    return "over 1d"


def _stats(trades: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    nets = [t["net"] for t in trades]
    wins = [x for x in nets if x > 0]
    rs = [t["r"] for t in trades if t.get("r") is not None]
    net = sum(nets, Decimal(0))
    return {
        "trades": n,
        "wins": len(wins),
        "win_rate": round(len(wins) / n * 100, 1) if n else None,
        "net": round(net, 2),
        "per_trade": round(net / n, 2) if n else None,
        "avg_r": round(sum(rs, Decimal(0)) / len(rs), 2) if rs else None,
    }


def _group(
    trades: list[dict[str, Any]], key: Callable[[dict[str, Any]], Any], order: Iterable[Any]
) -> list[dict[str, Any]]:
    by: dict[Any, list[dict[str, Any]]] = {}
    for t in trades:
        by.setdefault(key(t), []).append(t)
    return [{"key": k, **_stats(by[k])} for k in order if k in by]


def report_card(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """trades: dicts with symbol, side ('long'/'short'), opened_at, closed_at, pnl, fees and,
    when known, r, slip_entry_bps, slip_exit_bps, trend ('with' / 'against' / 'flat')."""
    for t in trades:
        t["net"] = Decimal(str(t["pnl"])) - Decimal(str(t.get("fees") or 0))
        t["_ist"] = t["opened_at"].astimezone(IST)
        t["_hold"] = hold_bucket((t["closed_at"] - t["opened_at"]).total_seconds())
    nets = [t["net"] for t in trades]
    gains = sum((x for x in nets if x > 0), Decimal(0))
    losses = -sum((x for x in nets if x < 0), Decimal(0))
    fees = sum((Decimal(str(t.get("fees") or 0)) for t in trades), Decimal(0))
    gross = sum((Decimal(str(t["pnl"])) for t in trades), Decimal(0))
    slips = [t["slip_entry_bps"] for t in trades if t.get("slip_entry_bps") is not None]
    xslips = [t["slip_exit_bps"] for t in trades if t.get("slip_exit_bps") is not None]
    summary = _stats(trades) | {
        "gross": round(gross, 2),
        "fees": round(fees, 2),
        "profit_factor": round(gains / losses, 2) if losses else None,
        "avg_win": round(gains / len([x for x in nets if x > 0]), 2) if gains else None,
        "avg_loss": round(-losses / len([x for x in nets if x < 0]), 2) if losses else None,
        "avg_slip_entry_bps": round(sum(slips) / len(slips), 1) if slips else None,
        "avg_slip_exit_bps": round(sum(xslips) / len(xslips), 1) if xslips else None,
    }
    by_hour = _group(trades, lambda t: t["_ist"].hour, range(24))
    out = {
        "summary": summary,
        "by_hour": by_hour,
        "by_weekday": _group(trades, lambda t: WEEKDAYS[t["_ist"].weekday()], WEEKDAYS),
        "by_symbol": _group(trades, lambda t: t["symbol"], sorted({t["symbol"] for t in trades})),
        "by_side": _group(trades, lambda t: t["side"], ["long", "short"]),
        "by_trend": _group(
            trades, lambda t: t.get("trend") or "unknown", ["with", "against", "flat", "unknown"]
        ),
        "by_hold": _group(trades, lambda t: t["_hold"], [h for _, h in HOLDS] + ["over 1d"]),
        "bad_hours": suggest_bad_hours(by_hour),
    }
    out["insights"] = insights(out)
    for t in trades:
        t.pop("_ist", None)
        t.pop("_hold", None)
    return out


def suggest_bad_hours(by_hour: list[dict[str, Any]], top: int = 6) -> list[int]:
    """Hours (IST) with enough trades that lost money overall, worst first."""
    bad = [h for h in by_hour if h["trades"] >= MIN_TRADES and h["net"] < 0]
    return [h["key"] for h in sorted(bad, key=lambda h: h["net"])[:top]]


def _money(v: Decimal) -> str:
    return f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def insights(card: dict[str, Any]) -> list[str]:
    """A few plain sentences: where the money goes."""
    s = card["summary"]
    out: list[str] = []
    if not s["trades"]:
        return ["No closed trades of yours in this period yet."]
    worst = [b for b in card["by_hour"] if b["trades"] >= MIN_TRADES]
    if worst:
        w = min(worst, key=lambda b: b["net"])
        if w["net"] < 0:
            out.append(
                f"Your worst hour is {w['key']:02d}:00-{(w['key'] + 1) % 24:02d}:00 IST:"
                f" {w['trades']} trades, {_money(w['net'])}."
            )
    trend = {b["key"]: b for b in card["by_trend"]}
    if "with" in trend and "against" in trend:
        a, b = trend["with"], trend["against"]
        out.append(
            f"With the 4h trend: {a['trades']} trades, {_money(a['net'])};"
            f" against it: {b['trades']} trades, {_money(b['net'])}."
        )
    if s["gross"] > 0 and s["fees"] > 0:
        share = s["fees"] / s["gross"] * 100
        if share >= 20:
            out.append(f"Fees took {share:.0f}% of your gross profit ({_money(-s['fees'])}).")
    if s["avg_slip_entry_bps"] is not None and s["avg_slip_entry_bps"] >= 5:
        out.append(
            f"Entries fill on average {s['avg_slip_entry_bps']} bps (0.01%) worse than planned:"
            " limit orders would save that."
        )
    sides = {b["key"]: b for b in card["by_side"]}
    if all(k in sides and sides[k]["trades"] >= MIN_TRADES for k in ("long", "short")):
        lo, sh = sides["long"], sides["short"]
        better, worse = (lo, sh) if lo["net"] >= sh["net"] else (sh, lo)
        if worse["net"] < 0 <= better["net"]:
            out.append(
                f"Your {better['key']}s make money ({_money(better['net'])}), your"
                f" {worse['key']}s lose ({_money(worse['net'])})."
            )
    return out or ["No clear weak spot yet: keep trading your plan."]


def entry_slip_bps(side: int, planned: Decimal, actual: Decimal) -> Decimal | None:
    """How much worse (positive) or better (negative) than planned the entry filled, in bps."""
    if not planned:
        return None
    return round((actual - planned) * side / planned * 10_000, 1)


def exit_slip_bps(side: int, stop: Decimal, actual: Decimal) -> Decimal | None:
    """A stop exit: how much worse (positive) than the stop price it filled, in bps."""
    if not stop:
        return None
    return round((stop - actual) * side / stop * 10_000, 1)


def as_ist(ts: datetime) -> str:
    return ts.astimezone(IST).strftime("%Y-%m-%d %H:%M")
