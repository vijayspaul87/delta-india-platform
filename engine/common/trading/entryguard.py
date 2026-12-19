"""Entry guard for automated trading (the bot and the strategies, paper and live alike):
two reasons not to open a new trade, from the Risk page.

- News blackout: no new entry from `news_blackout_min` minutes before to after a
  high-impact economic release (CPI, FOMC, NFP ...; econ_events from the news agent).
- Circuit breaker: a strategy that lost `breaker_losses` trades in a row today, or
  `breaker_daily_r` R in total today (UTC), opens nothing more until tomorrow.
- Side guard (paper and live, every strategy together; `side_guard`):
  - cooldown: SIDE_LOSSES losing trades on one side of a symbol within SIDE_WINDOW_H hours
    (any strategy) and that side waits SIDE_COOLDOWN_H hours from the last of them;
  - reversal lock: after a 30m trend-reversal alert (signal.reversal), the other side waits
    until a 1h candle closes back beyond the reversal's stop, or REVERSAL_LOCK_H hours pass.

Open trades keep their stops and exits; only new entries wait. Manual orders are not blocked.
Paper trades wait for the news blackout and the side guard, not the circuit breaker.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.limits import RiskLimits

SIDE_LOSSES = 3
SIDE_WINDOW_H = 6
SIDE_COOLDOWN_H = 4
REVERSAL_LOCK_H = 24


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


async def side_cooldown(pool: Any, symbol: str, side: str, now: datetime) -> str | None:
    rows = await pool.fetch(
        "SELECT closed_at FROM bot_trades WHERE symbol = $1 AND side = $2 AND closed_at >= $3"
        " AND closed_at <= $4 AND pnl_usd < 0 AND result NOT IN ('refused', 'cancelled')"
        " ORDER BY closed_at DESC",
        symbol,
        side,
        now - timedelta(hours=SIDE_WINDOW_H),
        now,
    )
    if len(rows) < SIDE_LOSSES:
        return None
    until = rows[0]["closed_at"] + timedelta(hours=SIDE_COOLDOWN_H)
    if now >= until:
        return None
    word = "longs" if side == "buy" else "shorts"
    return (
        f"side cooldown: {len(rows)} losing {symbol} {word} in {SIDE_WINDOW_H} h"
        f" ({word} wait until {until:%H:%M} UTC)"
    )


async def reversal_lock(pool: Any, symbol: str, side: str, now: datetime) -> str | None:
    """A reversal UP (a buy) holds new sells, a reversal DOWN holds new buys, until a 1h
    candle closes back beyond the reversal's stop (it failed) or REVERSAL_LOCK_H pass."""
    other = "sell" if side == "buy" else "buy"
    r = await pool.fetchrow(
        "SELECT ts, (payload->>'stop')::numeric AS stop FROM alert_log"
        " WHERE kind = 'signal.reversal' AND payload->>'symbol' = $1 AND payload->>'side' = $2"
        " AND payload->>'stop' IS NOT NULL AND ts >= $3 AND ts <= $4 ORDER BY ts DESC LIMIT 1",
        symbol,
        other,
        now - timedelta(hours=REVERSAL_LOCK_H),
        now,
    )
    if r is None:
        return None
    # the last 1m candle of each hour (minute 59) closes the 1h candle; beyond the stop is
    # below it for a reversal UP (d = 1), above it for a reversal DOWN (d = -1)
    if await pool.fetchval(
        "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND ts >= $2"
        " AND ts <= $4 AND extract(minute FROM ts) = 59 AND (close - $3) * $5 < 0 LIMIT 1",
        symbol,
        r["ts"],
        r["stop"],
        now - timedelta(minutes=1),
        1 if other == "buy" else -1,
    ):
        return None
    word = "UP" if other == "buy" else "DOWN"
    return (
        f"reversal lock: trend reversal {word} on {symbol} at {r['ts']:%H:%M} UTC"
        f" (no {'shorts' if side == 'sell' else 'longs'} until a 1h close beyond"
        f" {float(r['stop']):,.1f} or {REVERSAL_LOCK_H} h)"
    )


async def side_guard(pool: Any, symbol: str, side: str, now: datetime) -> str | None:
    """Why a new entry on this side of the symbol must wait, or None (every strategy)."""
    return await side_cooldown(pool, symbol, side, now) or await reversal_lock(
        pool, symbol, side, now
    )


async def entry_block(
    pool: Any,
    lim: RiskLimits,
    strategy: str,
    mode: str,
    now: datetime,
    symbol: str | None = None,
    side: str | None = None,
) -> str | None:
    """Why an automated entry must wait, or None. Paper takes every trade it can (more data,
    no money at risk): the news blackout (its fills there would be unreal) and the side guard
    (don't keep fighting the move) apply, not the circuit breaker."""
    blocked = await news_blackout(pool, lim, now)
    if not blocked and symbol and side:
        blocked = await side_guard(pool, symbol, side, now)
    if blocked or mode == "paper":
        return blocked
    return await circuit_breaker(pool, lim, strategy, mode, now)
