"""The challenge: the app's paper trades against your manual trades, same period, same unit.

Both sides are measured in R (profit or loss divided by the risk planned at entry) BEFORE Delta's
trading fees, as you asked. The app's trades are graded from its market_calls rows (2R target,
stop = -1R). Your trades count only when they had a planned stop; the rest are listed, not
scored. A side needs MIN_TRADES graded trades before a winner is called.
"""

from __future__ import annotations

from dataclasses import dataclass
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
