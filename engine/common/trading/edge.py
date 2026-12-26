"""Edge-fading guard: is a bot / strategy doing clearly worse lately than its own record?

Each strategy's closed trades (bot_trades, paper and live, with R) are split into the last
RECENT trades and the ones before (its record, at least MIN_BASE). It is flagged when the
recent average R is below zero AND below the record's average by more than Z standard errors
(sd of the record / sqrt(RECENT)): a bad run that chance alone rarely explains. Then, per the
Risk page (`edge_guard`): alert, or alert and pause the strategy (strategies.paused; ones
without a switch there, like the autopilot and Jarvis, are only alerted). Once a week at most
per strategy (edge_checks); `edge_guard_skip` lists strategies it leaves alone.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import mean, stdev
from typing import Any

from engine.common.bus import RedisBus
from engine.common.trading.limits import LimitStore
from engine.common.trading.streams import ALERTS

RECENT = 20
MIN_BASE = 30
Z = 1.5
QUIET_DAYS = 7
NO_SWITCH = {"autopilot", "jarvis"}  # paused on their own pages (books), not strategies.paused


def edge_fading(recent: list[float], base: list[float]) -> dict[str, float] | None:
    """The numbers when the recent trades do clearly worse than the record, else None."""
    if len(recent) < RECENT or len(base) < MIN_BASE:
        return None
    m_r, m_b = mean(recent), mean(base)
    sd = stdev(base) or 1.0
    line = m_b - Z * sd / math.sqrt(len(recent))
    if m_r < 0 and m_r < line:
        return {"recent_r": round(m_r, 3), "base_r": round(m_b, 3), "line": round(line, 3)}
    return None


async def edge_report(pool: Any) -> list[dict[str, Any]]:
    """Every strategy with closed trades: recent vs record (for the Bot page)."""
    names = [
        r["strategy"]
        for r in await pool.fetch(
            "SELECT DISTINCT strategy FROM bot_trades WHERE r_mult IS NOT NULL"
            " AND closed_at IS NOT NULL ORDER BY strategy"
        )
    ]
    out = []
    for name in names:
        rs = [
            float(r["r_mult"])
            for r in await pool.fetch(
                "SELECT r_mult FROM bot_trades WHERE strategy = $1 AND r_mult IS NOT NULL"
                " AND closed_at IS NOT NULL ORDER BY closed_at DESC LIMIT 300",
                name,
            )
        ]
        recent, base = rs[:RECENT], rs[RECENT:]
        flag = edge_fading(recent, base)
        out.append({
            "strategy": name,
            "trades": len(rs),
            "recent_r": round(mean(recent), 3) if recent else None,
            "base_r": round(mean(base), 3) if base else None,
            "fading": flag is not None,
            "enough": len(recent) >= RECENT and len(base) >= MIN_BASE,
        })  # fmt: skip
    return out


async def check_edges(pool: Any, bus: RedisBus, now: datetime) -> list[dict[str, Any]]:
    """Alert / pause the strategies whose edge is fading (Risk page: edge_guard)."""
    lim = await LimitStore(pool).load(None)
    if lim.edge_guard == "off":
        return []
    skip = lim.edge_skip_set()
    done = []
    for row in await edge_report(pool):
        name = row["strategy"]
        if not row["fading"] or name in skip:
            continue
        last = await pool.fetchval("SELECT flagged_at FROM edge_checks WHERE strategy = $1", name)
        if last is not None and last > now - timedelta(days=QUIET_DAYS):
            continue
        action = "alert"
        if lim.edge_guard == "pause" and name in NO_SWITCH:
            action = "alert_only"
        elif lim.edge_guard == "pause":
            paused = await pool.fetchval(
                "UPDATE strategies SET paused = true, updated_by = 'agent:edge', updated_at = now()"
                " WHERE name = $1 RETURNING name",
                name,
            )
            if name == "pullback":  # the bot: its switch is the Bot page's mode
                paused = await pool.fetchval(
                    "UPDATE bot_config SET mode = 'off', updated_by = 'agent:edge',"
                    " updated_at = now() WHERE id = 1 AND mode <> 'off' RETURNING 'pullback'"
                )
            action = "pause" if paused else "alert_only"
        await pool.execute(
            "INSERT INTO edge_checks (strategy, flagged_at, recent_r, base_r, action)"
            " VALUES ($1, $2, $3, $4, $5) ON CONFLICT (strategy) DO UPDATE SET"
            " flagged_at = $2, recent_r = $3, base_r = $4, action = $5",
            name, now, Decimal(str(row["recent_r"])), Decimal(str(row["base_r"])), action,
        )  # fmt: skip
        what = {"pause": "paused it", "alert_only": "pause it on its own page (Bot)",
                "alert": "consider pausing it (Strategies page)"}[action]  # fmt: skip
        await bus.publish_json(
            ALERTS,
            "edge.fading",
            {
                "severity": "important",
                "strategy": name,
                "title": f"{name}: edge fading — last {RECENT} trades average"
                f" {row['recent_r']:+.2f}R vs {row['base_r']:+.2f}R before; {what}",
                "recent_r": str(row["recent_r"]),
                "base_r": str(row["base_r"]),
                "action": action,
            },
        )
        done.append({"strategy": name, "action": action})
    return done
