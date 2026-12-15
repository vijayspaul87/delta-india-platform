"""Entry guard for automated trading (the bot and the strategies, paper and live alike):
two reasons not to open a new trade, from the Risk page.

- News blackout: no new entry from `news_blackout_min` minutes before to after a
  high-impact economic release (CPI, FOMC, NFP ...; econ_events from the news agent).
- Circuit breaker: a strategy that lost `breaker_losses` trades in a row today, or
  `breaker_daily_r` R in total today (UTC), opens nothing more until tomorrow.

Open trades keep their stops and exits; only new entries wait. Manual orders are not blocked.
Paper trades only wait for the news blackout: they take every other trade they can.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.limits import RiskLimits


async def news_blackout(pool: Any, lim: RiskLimits, now: datetime) -> str | None:
    if lim.news_blackout_min <= 0:
        return None
    w = timedelta(minutes=lim.news_blackout_min)
    r = await pool.fetchrow(
        "SELECT title, at FROM econ_events WHERE impact = 'High' AND at BETWEEN $1 AND $2"
        " ORDER BY at LIMIT 1",
        now - w,
        now + w,
    )
    if r is None:
        return None
    return (
        f"news blackout: US {r['title']} at {r['at']:%H:%M} UTC"
        f" (no new entries {lim.news_blackout_min} min either side)"
    )


def breaker_trip(results: list[tuple[Decimal, Decimal]], lim: RiskLimits) -> str | None:
    """results: today's closed trades (pnl, risk), oldest first."""
    if lim.breaker_losses > 0:
        run = 0
        for pnl, _ in reversed(results):
            if pnl >= 0:
                break
            run += 1
        if run >= lim.breaker_losses:
            return f"circuit breaker: {run} losses in a row today (pauses until tomorrow, UTC)"
    if lim.breaker_daily_r > 0:
        total = sum((p / r for p, r in results if r), Decimal(0))
        if total <= -lim.breaker_daily_r:
            return f"circuit breaker: {total:.1f}R today (pauses until tomorrow, UTC)"
    return None


async def circuit_breaker(
    pool: Any, lim: RiskLimits, strategy: str, mode: str, now: datetime
) -> str | None:
    if lim.breaker_losses <= 0 and lim.breaker_daily_r <= 0:
        return None
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = await pool.fetch(
        "SELECT pnl_usd, risk_usd FROM bot_trades WHERE strategy = $1 AND mode = $2"
        " AND closed_at >= $3 AND pnl_usd IS NOT NULL AND result NOT IN ('refused', 'cancelled')"
        " ORDER BY closed_at",
        strategy,
        mode,
        day,
    )
    return breaker_trip([(Decimal(r["pnl_usd"]), Decimal(r["risk_usd"])) for r in rows], lim)


async def entry_block(
    pool: Any, lim: RiskLimits, strategy: str, mode: str, now: datetime
) -> str | None:
    """Why an automated entry must wait, or None. Paper takes every trade it can (more data,
    no money at risk): only the news blackout applies, as its fills there would be unreal."""
    if mode == "paper":
        return await news_blackout(pool, lim, now)
    return await news_blackout(pool, lim, now) or await circuit_breaker(
        pool, lim, strategy, mode, now
    )
