"""The daily summary: what the platform did in the last 24 hours, in a few lines for the
phone (sent by the Alert agent once a day at ALERT_DAILY_SUMMARY_UTC)."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common.fx import inr, usd_inr
from engine.common.trading.killswitch import get_kill_state


def _origin_group(origin: str | None) -> str:
    if not origin:
        return "other"
    if origin.startswith("webhook:"):
        return "TradingView"
    if origin.startswith("strategy:"):
        return origin.removeprefix("strategy:")
    return origin  # manual, external, ...


async def build_summary(
    pool: asyncpg.Pool, now: datetime, *, asset: str = "USD"
) -> tuple[str, str, dict[str, Any]]:
    since = now - timedelta(hours=24)
    eq_now = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 ORDER BY ts DESC LIMIT 1", asset
    )
    eq_then = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts <= $2 ORDER BY ts DESC"
        " LIMIT 1",
        asset,
        since,
    ) or await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts > $2 ORDER BY ts LIMIT 1",
        asset,
        since,
    )
    fills = await pool.fetch(
        "SELECT origin, count(*) AS n FROM fills WHERE ts > $1 GROUP BY origin", since
    )
    by_source: dict[str, int] = {}
    for r in fills:
        g = _origin_group(r["origin"])
        by_source[g] = by_source.get(g, 0) + int(r["n"])
    hooks = await pool.fetchrow(
        "SELECT count(*) FILTER (WHERE accepted) AS ok, count(*) FILTER (WHERE NOT accepted) AS bad"
        " FROM webhook_deliveries WHERE received_at > $1 AND webhook_id IS NOT NULL",
        since,
    )
    strat = await pool.fetch(
        "SELECT name, kind, count(*) AS n FROM strategy_events WHERE ts > $1"
        " AND kind IN ('entry', 'exit', 'skip', 'error') GROUP BY name, kind ORDER BY name",
        since,
    )
    rejected = await pool.fetchval(
        "SELECT count(*) FROM order_intents WHERE created_at > $1 AND status = 'rejected'", since
    )
    positions = await pool.fetch("SELECT symbol, size FROM positions WHERE size <> 0")
    kill = await get_kill_state(pool)

    rate = await usd_inr(pool)
    change = None
    if eq_now is not None and eq_then:
        change = Decimal(eq_now) - Decimal(eq_then)
    lines: list[str] = []
    if eq_now is not None:
        pct = (
            f" ({change / Decimal(eq_then) * 100:+.2f}%)" if change is not None and eq_then else ""
        )
        lines.append(
            f"Equity {Decimal(eq_now):,.2f} {asset}"
            + (f" ({inr(eq_now, rate)})" if rate else "")
            + (f", {change:+,.2f}{pct} in 24h" if change is not None else "")
            + (f" ({inr(change, rate, signed=True)})" if rate and change is not None else "")
        )
    n_fills = sum(by_source.values())
    lines.append(
        f"Fills: {n_fills}"
        + (
            " (" + ", ".join(f"{k} {v}" for k, v in sorted(by_source.items())) + ")"
            if n_fills
            else ""
        )
    )
    if hooks and (hooks["ok"] or hooks["bad"]):
        lines.append(f"TradingView alerts: {hooks['ok']} accepted, {hooks['bad']} refused")
    if strat:
        per: dict[str, list[str]] = {}
        for r in strat:
            per.setdefault(r["name"], []).append(f"{r['n']} {r['kind']}")
        lines.append("Strategies: " + "; ".join(f"{k} {', '.join(v)}" for k, v in per.items()))
    if rejected:
        lines.append(f"Orders refused by Risk: {rejected}")
    lines.append(
        "Open positions: "
        + (", ".join(f"{r['symbol']} {int(r['size']):+d}" for r in positions) or "none")
    )
    if kill.active:
        lines.append("KILL SWITCH IS ON")
    title = "Daily summary"
    if change is not None:
        title += f": {change:+,.2f} {asset}"
    payload = {
        "severity": "important",
        "equity": str(eq_now) if eq_now is not None else None,
        "change_24h": str(change) if change is not None else None,
        "fills": by_source,
        "positions": {r["symbol"]: int(r["size"]) for r in positions},
        "kill": kill.active,
        "usd_inr": str(rate) if rate else None,
    }
    return title, "\n".join(lines), payload
