"""The challenge: the app's paper trades against your manual trades, same period, same unit.

Both sides are measured in R (profit or loss divided by the risk planned at entry) BEFORE Delta's
trading fees, as you asked. The app's trades are graded from its market_calls rows (2R target,
stop = -1R). Your trades count only when they had a planned stop; the rest are listed, not
scored. A side needs MIN_TRADES graded trades before a winner is called.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

MIN_TRADES = 10
R_OF = {"target": 2.0, "stop": -1.0, "time": 0.0}


@dataclass(frozen=True)
class Side:
    name: str
    trades: int
    wins: int
    total_r: float
    avg_r: float


def _side(name: str, rs: list[float]) -> Side:
    n = len(rs)
    return Side(
        name=name,
        trades=n,
        wins=sum(1 for r in rs if r > 0),
        total_r=round(sum(rs), 2),
        avg_r=round(sum(rs) / n, 2) if n else 0.0,
    )


def app_r(calls: list[dict[str, Any]]) -> list[float]:
    """R of each graded app call (outcome target/stop/time); open or WAIT calls are skipped."""
    return [R_OF[c["outcome"]] for c in calls if c.get("outcome") in R_OF]


def own_r(trades: list[dict[str, Any]]) -> tuple[list[float], list[Any]]:
    """R of each of your trades that had a planned stop; the rest are returned as unscored."""
    scored, unscored = [], []
    for t in trades:
        risk = t.get("risk")
        if risk and float(risk) > 0 and t.get("pnl_gross") is not None:
            scored.append(float(t["pnl_gross"]) / float(risk))
        else:
            unscored.append(t.get("id"))
    return scored, unscored


def scoreboard(calls: list[dict[str, Any]], trades: list[dict[str, Any]]) -> dict[str, Any]:
    app = _side("app", app_r(calls))
    own_rs, unscored = own_r(trades)
    own = _side("you", own_rs)
    if min(app.trades, own.trades) < MIN_TRADES:
        leader = "too early"
    elif app.avg_r == own.avg_r:
        leader = "tie"
    else:
        leader = "app" if app.avg_r > own.avg_r else "you"
    return {"app": app, "you": own, "leader": leader, "unscored_trades": unscored}


PAIR_WINDOW = timedelta(minutes=60)  # an app call this close to your entry is the one you faced


def pair(trade: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Your closed trade against the app's graded call on the same symbol and side, opened
    within PAIR_WINDOW of yours. None when you had no scored R or the app had no such call."""
    if trade.get("r") is None:
        return None
    side = "buy" if trade["direction"] > 0 else "sell"
    best: tuple[timedelta, dict[str, Any]] | None = None
    for c in calls:
        if c["symbol"] != trade["symbol"] or c["idea_side"] != side:
            continue
        if c.get("outcome") not in R_OF:
            continue
        gap = abs(c["created_at"] - trade["opened_at"])
        if gap <= PAIR_WINDOW and (best is None or gap < best[0]):
            best = (gap, c)
    if best is None:
        return None
    app = R_OF[best[1]["outcome"]]
    you = float(trade["r"])
    winner = "you" if you > app else "app" if app > you else "tie"
    return {
        "symbol": trade["symbol"],
        "side": side,
        "you": round(you, 2),
        "app": app,
        "winner": winner,
        "call_id": best[1]["id"],
    }


async def duels(pool: Any, bus: Any, days: int = 7) -> list[dict[str, Any]]:
    """Announce each new duel once: your closed trades in the last `days` paired with the app's
    calls. Returns the duels announced now."""
    from engine.common.trading.mycard import my_card
    from engine.common.trading.streams import ALERTS

    card = await my_card(pool, days=days)
    calls = [
        dict(r)
        for r in await pool.fetch(
            "SELECT id, symbol, idea_side, outcome, created_at FROM market_calls"
            " WHERE created_at > now() - make_interval(days => $1)"
            " AND outcome IN ('target', 'stop', 'time')",
            days,
        )
    ]
    announced = []
    for t in card["trades"]:
        if t.get("r") is None:
            continue
        key = f"{t['symbol']}:{t['opened_at'].isoformat()}"
        trade = {
            "symbol": t["symbol"],
            "direction": 1 if t["side"] == "long" else -1,
            "opened_at": t["opened_at"],
            "r": t["r"],
        }
        p = pair(trade, calls)
        if p is None:
            continue
        row = await pool.fetchrow(
            "INSERT INTO challenge_duels (trade_key, symbol, side, you_r, app_r, winner, call_id)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (trade_key) DO NOTHING RETURNING *",
            key, p["symbol"], p["side"], p["you"], p["app"], p["winner"], p["call_id"],
        )  # fmt: skip
        if row is None:
            continue  # announced before
        head = {"you": "✅ YOU WON", "app": "❌ THE APP WON", "tie": "🤝 TIE"}[p["winner"]]
        await bus.publish_json(
            ALERTS,
            "challenge.duel",
            {
                "severity": "info",
                "agent": f"challenge:{key}",
                "id": f"duel:{key}",
                "title": f"{head} · {p['symbol']} {p['side'].upper()} duel",
                "you_r": p["you"],
                "app_r": p["app"],
                "winner": p["winner"],
                "reason": (
                    f"Your trade {p['you']:+.2f}R against the app's call {p['app']:+.1f}R,"
                    " both before Delta's fees."
                ),
            },
        )
        announced.append(p)
    return announced
