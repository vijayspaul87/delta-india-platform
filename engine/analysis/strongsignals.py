"""STRONG and calm-month signals with their entry and exit, for the chart, Jarvis and the owner.

Two sources: the STRONG calls (market_calls, engine/analysis/conviction.py) with the paper trade
made of each, and the calm-month bot's own paper trades. From the same moment and side they
are one signal: the calm one, because it is a STRONG too. Read-only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import calm
from engine.analysis.conviction import SOURCE, TRAIL_ATR
from engine.strategies.registry import CALM_STRATEGY, CONVICTION_STRATEGY, strategy_name

DAYS = 60
SAME_S = 600  # a STRONG and a calm trade this close are the same idea (a review takes seconds)
NOT_A_TRADE = ["refused", "cancelled", "expired"]


def trail(side: str, entry: float, stop0: float, atr: float) -> tuple[float, float]:
    """(the best price from which the stop moves up, how far it then stays behind)."""
    d = 1 if side == "buy" else -1
    return entry + d * (TRAIL_ATR * atr - abs(entry - stop0)), TRAIL_ATR * atr


def _row(kind: str, r: Any) -> dict[str, Any]:
    x = json.loads(r["exits"]) if isinstance(r["exits"], str) else (r["exits"] or {})
    entry, stop0 = float(r["entry"]), float(x.get("stop0") or r["stop"])
    start, behind = trail(r["side"], entry, stop0, float(x.get("atr") or 0))
    word = "BUY" if r["side"] == "buy" else "SELL"
    held = (r["review"] or "").startswith("hold:")
    return {
        "kind": kind,
        "strategy": strategy_name(CALM_STRATEGY if kind == "calm" else CONVICTION_STRATEGY),
        "time": int(r["at"].timestamp()),
        "side": r["side"],
        "call": "WAIT" if held else word,
        "status": "held" if held else "closed" if r["done"] else "open",
        "entry": entry,
        "stop0": stop0,
        "stop": float(r["stop"]),
        "trail_from": round(start, 2),
        "trail_points": round(behind, 2),
        "exit": None if r["exit"] is None else float(r["exit"]),
        "exit_time": None if r["closed_at"] is None else int(r["closed_at"].timestamp()),
        "r": None if r["r"] is None else round(float(r["r"]), 2),
        "why": r["review"][5:].strip() if held else None,
    }


async def _stop_now(pool: Any, symbol: str, s: dict[str, Any], x: dict[str, Any],
                    now: datetime) -> float:  # fmt: skip
    """Where the stop of a running signal is, from the 1m candles since it (the exits of
    bot.paper_exit_trail). Not only from its paper trade: a STRONG the paper bot skipped has none,
    and its stop would seem never to move (owner's chart, 2026-12-31)."""
    up = s["side"] == "buy"
    d, start = 1 if up else -1, datetime.fromtimestamp(s["time"] // 60 * 60 + 60, UTC)
    best = await pool.fetchval(
        f"SELECT {'max(high)' if up else 'min(low)'} FROM candles WHERE symbol = $1"  # noqa: S608
        " AND resolution = '1m' AND NOT is_mark AND ts >= $2 AND ts < $3",
        symbol, start, now,
    )  # fmt: skip
    if best is None:
        return float(s["stop"])
    gain, risk = (float(best) - s["entry"]) * d, abs(s["entry"] - s["stop0"])
    stops = [s["stop"]]
    if float(x.get("be_r") or 0) > 0 and gain >= float(x["be_r"]) * risk:
        stops.append(s["entry"])
    behind = float(x.get("mult") or 0) * float(x.get("atr") or 0)
    if behind > 0 and gain >= float(x.get("after_r") or 0) * risk:
        stops.append(round(float(best) - d * behind, 1))
    return float(max(stops) if up else min(stops))


async def signals(pool: Any, symbol: str, days: int = DAYS,
                  now: datetime | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The signals of `days`, oldest first."""
    since = (now or datetime.now(UTC)) - timedelta(days=days)
    strong = await pool.fetch(
        "SELECT m.idea_side AS side, m.created_at AS at, m.entry, m.exits, m.review,"
        " coalesce(b.stop_loss, m.stop::numeric) AS stop, b.exit_price AS exit, b.closed_at,"
        " coalesce(b.r_mult::float8, m.r) AS r,"
        " (CASE WHEN b.id IS NULL THEN m.outcome IS NOT NULL ELSE b.closed_at IS NOT NULL END)"
        " AS done FROM market_calls m LEFT JOIN bot_trades b ON b.mode = 'paper' AND b.setup_id ="
        " $3 || ':' || m.symbol || ':' || extract(epoch FROM m.created_at)::bigint"
        " WHERE m.source = $4 AND m.symbol = $1 AND m.created_at > $2 AND m.confidence = 'high'"
        " AND m.exits IS NOT NULL ORDER BY m.created_at",
        symbol, since, CONVICTION_STRATEGY, SOURCE,
    )  # fmt: skip
    quiet = await pool.fetch(
        "SELECT side, filled_at AS at, entry, trail AS exits, NULL::text AS review,"
        " stop_loss AS stop, exit_price AS exit, closed_at, r_mult AS r,"
        " closed_at IS NOT NULL AS done FROM bot_trades WHERE mode = 'paper' AND strategy = $3"
        " AND symbol = $1 AND filled_at > $2 AND NOT (coalesce(result, '') = ANY($4::text[]))"
        " ORDER BY filled_at",
        symbol, since, CALM_STRATEGY, NOT_A_TRADE,
    )  # fmt: skip
    now = now or datetime.now(UTC)

    async def row(kind: str, r: Any) -> dict[str, Any]:
        s = _row(kind, r)
        if s["status"] == "open":
            x = json.loads(r["exits"]) if isinstance(r["exits"], str) else (r["exits"] or {})
            s["stop"] = await _stop_now(pool, symbol, s, x, now)
        return s

    out = [await row("calm", r) for r in quiet]
    twin = [(s["time"], s["side"]) for s in out]
    out += [s for s in [await row("strong", r) for r in strong]
            if not any(side == s["side"] and abs(t - s["time"]) <= SAME_S
                       for t, side in twin)]  # fmt: skip
    return sorted(out, key=lambda s: s["time"])


async def board(pool: Any, symbol: str, days: int = DAYS) -> dict[str, Any]:
    """The signals, what to do now (the newest one still running, else WAIT) and the month."""
    rows = await signals(pool, symbol, days)
    going = next((s for s in reversed(rows) if s["status"] == "open"), None)
    return {
        "symbol": symbol,
        "now": going["call"] if going else "WAIT",
        "running": going,
        "month": (m := await calm.state(pool, symbol)),
        "month_words": calm.words(m),
        "signals": rows,
    }


def line(s: dict[str, Any]) -> str:
    """One signal in words."""
    head = (f"{datetime.fromtimestamp(s['time'], UTC):%d %b %H:%M} UTC {s['call']} by"
            f" {s['strategy']}: entry {s['entry']:,.1f}")  # fmt: skip
    if s["status"] == "held":
        return f"{head}, held back ({s['why']})"
    if s["status"] == "open":
        return (f"{head}, running, stop now {s['stop']:,.1f}; no target, the stop follows"
                f" {s['trail_points']:,.0f} points behind from {s['trail_from']:,.1f}")  # fmt: skip
    out = f", exit {s['exit']:,.1f}" if s["exit"] is not None else ", finished"
    return head + out + (f" ({s['r']:+.2f}R)" if s["r"] is not None else "")


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    rows = b["signals"]
    now = (f"{b['now']} is running: {line(b['running'])}" if b["running"]
           else "WAIT, no STRONG or calm-month signal is running")  # fmt: skip
    out = [f"{b['symbol']}: {now}.", f"The month is {b['month_words']}."]
    out += [f"- {line(s)}" for s in rows[-8:][::-1]]
    return "\n".join(out)
