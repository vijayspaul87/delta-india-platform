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
    until a 1h candle closes back beyond the reversal's stop, or REVERSAL_LOCK_H hours pass;
  - bounce filter: in a 4h downtrend (EMA 50/200, as the strategies), when price has risen
    more than BOUNCE_ATR x ATR(1h) from the last day's 15m swing low and the 15m lows are
    rising, no new short until a 15m lower high forms (the bounce has ended); the same upside
    down in a 4h uptrend: after such a drop from the swing high with falling 15m highs, no
    new long until a 15m higher low.
- Lab verdict (`lab_guard`): a strategy (or autopilot setup) that the latest backtest run
  on this symbol (within LAB_MAX_AGE_D days) judged losing, in both halves of the period,
  opens nothing new on that symbol until a later run says otherwise. Its blocked signals
  are still logged and scored, so it keeps being measured.
- Every block with the signal's plan is logged (entry_blocks, `log_block`) and later scored
  against the candles (`resolve_blocks`): a stop hit first = a loss saved, the target = a
  winner missed (`block_stats`, Jarvis's guard_stats tool).

Open trades keep their stops and exits; only new entries wait. Manual orders are not blocked.
Paper trades wait for the news blackout and the side guard, not the circuit breaker.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.limits import RiskLimits
from engine.strategies.mtf import MtfParams, htf_trend_series
from engine.strategies.ta import Bar, atr, resample

SIDE_LOSSES = 3
SIDE_WINDOW_H = 6
SIDE_COOLDOWN_H = 4
REVERSAL_LOCK_H = 24
BOUNCE_ATR = 1.5  # rise from the swing low, in ATR(1h), that makes it a bounce
SWING_BARS = 96  # the swing low: the lowest 15m low of the last day
PIVOT = 2  # a 15m pivot high / low: higher / lower than 2 bars either side
RESOLVE_H = 72  # a blocked signal that hit neither stop nor target in 3 days: none
LAB_MAX_AGE_D = 30  # a backtest run older than this no longer stops anything
# autopilot setup -> its row in the backtest lab (the idea types are tested as the bot's idea
# strategies; the OB zone idea has no row of its own)
LAB_SETUP = {"retest": "missed_retest", "failed": "missed_failed", "confluence": "confluence",
             "frvp": "frvp_poc", "filtered": "missed_near", "reversal": "missed_reversal",
             "pullback": "pullback", "countertrend": "countertrend"}  # fmt: skip
LAB_AUTOPILOT = ("pullback", "countertrend")  # rows the lab tests as the autopilot's own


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


def _pivots(vals: list[float], high: bool) -> list[int]:
    out = []
    for i in range(PIVOT, len(vals) - PIVOT):
        left, right = vals[i - PIVOT : i], vals[i + 1 : i + 1 + PIVOT]
        if high and vals[i] > max(left) and vals[i] >= max(right):
            out.append(i)
        elif not high and vals[i] < min(left) and vals[i] <= min(right):
            out.append(i)
    return out


def _bounce(w: list[Bar], atr_1h: float) -> tuple[float, float] | None:
    """A bounce up from the window's lowest low: (rise, low), or None (see bounce_check)."""
    lows, highs = [b.low for b in w], [b.high for b in w]
    lo = min(range(len(w)), key=lambda i: lows[i])
    rise = w[-1].close - lows[lo]
    if rise <= BOUNCE_ATR * atr_1h:
        return None
    ph = [i for i in _pivots(highs, True) if i > lo]
    if len(ph) >= 2 and highs[ph[-1]] < highs[ph[-2]]:
        return None  # a 15m lower high: the bounce has ended
    pl = [lows[lo]] + [lows[i] for i in _pivots(lows, False) if i > lo]
    if len(pl) >= 2 and pl[-1] <= pl[-2]:
        return None  # a lower low: not a clean bounce
    return rise, lows[lo]


def bounce_check(b15: list[Bar], atr_1h: float, trend: int, side: str = "sell") -> str | None:
    """From closed 15m bars, or None: a short against a bounce in a 4h downtrend (trend -1),
    or a long against a pullback in a 4h uptrend (trend 1; the same rule upside down)."""
    want = -1 if side == "sell" else 1
    if trend != want or atr_1h <= 0 or len(b15) < 2 * PIVOT + 2:
        return None
    w = b15[-SWING_BARS:]
    if side == "buy":  # mirror the prices: a drop from a high becomes a rise from a low
        w = [Bar(b.time, -b.open, -b.low, -b.high, -b.close, b.volume) for b in w]
    hit = _bounce(w, atr_1h)
    if hit is None:
        return None
    move, ext = hit
    if side == "sell":
        return (
            f"bounce filter: up {move:,.1f} ({move / atr_1h:.1f}x the 1h ATR) from the"
            f" {ext:,.1f} low in a 4h downtrend, 15m lows rising"
            f" (no shorts until a 15m lower high)"
        )
    return (
        f"bounce filter: down {move:,.1f} ({move / atr_1h:.1f}x the 1h ATR) from the"
        f" {-ext:,.1f} high in a 4h uptrend, 15m highs falling"
        f" (no longs until a 15m higher low)"
    )


async def _bars_4h(pool: Any, symbol: str, now: datetime, mark: bool) -> list[Bar]:
    rows = await pool.fetch(
        "SELECT extract(epoch FROM b)::bigint AS t, (array_agg(open ORDER BY ts))[1]::float8"
        " AS o, max(high)::float8 AS h, min(low)::float8 AS l,"
        " (array_agg(close ORDER BY ts DESC))[1]::float8 AS c FROM ("
        "  SELECT date_bin('4 hours', ts, 'epoch'::timestamptz) AS b, ts, open, high, low, close"
        "  FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark = $2"
        "  AND ts >= $3 AND ts < date_bin('4 hours', $4::timestamptz, 'epoch'::timestamptz)"
        ") x GROUP BY b ORDER BY b",
        symbol,
        mark,
        now - timedelta(days=40),
        now,
    )
    return [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], 0.0) for r in rows]


async def bounce_filter(pool: Any, symbol: str, side: str, now: datetime) -> str | None:
    mark = bool(
        await pool.fetchval(
            "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark"
            " AND ts > $2::timestamptz - interval '1 day' AND ts <= $2 LIMIT 1",
            symbol,
            now,
        )
    )
    h4 = await _bars_4h(pool, symbol, now, mark)
    p = MtfParams()
    if len(h4) < p.htf_ema_slow:
        return None  # not enough history for the 4h trend
    trend = htf_trend_series(h4, p)[-1]
    if trend != (-1 if side == "sell" else 1):
        return None
    rows = await pool.fetch(
        "SELECT extract(epoch FROM ts)::bigint AS t, open::float8 AS o, high::float8 AS h,"
        " low::float8 AS l, close::float8 AS c FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND is_mark = $2 AND ts >= $3 AND ts < $4 ORDER BY ts",
        symbol,
        mark,
        now - timedelta(days=2),
        now,
    )
    one = [Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"], 0.0) for r in rows]
    cut = int(now.timestamp())
    b15 = [b for b in resample(one, 15) if b.time + 900 <= cut]
    b60 = [b for b in resample(one, 60) if b.time + 3600 <= cut]
    a = atr(b60, 14)
    if not a or a[-1] != a[-1]:
        return None
    return bounce_check(b15, float(a[-1]), trend, side)


async def side_guard(pool: Any, symbol: str, side: str, now: datetime) -> str | None:
    """Why a new entry on this side of the symbol must wait, or None (every strategy)."""
    return (
        await side_cooldown(pool, symbol, side, now)
        or await reversal_lock(pool, symbol, side, now)
        or await bounce_filter(pool, symbol, side, now)
    )


async def lab_guard(
    pool: Any, key: str, symbol: str, now: datetime, autopilot: bool = False
) -> str | None:
    """Why the backtest lab says no to this strategy on this symbol, or None. `key` is the
    lab's strategy key; autopilot rows (its own pullback / counter-trend replay) only match
    with autopilot=True (the bot has a 'pullback' strategy too)."""
    if autopilot != (key in LAB_AUTOPILOT):
        return None
    r = await pool.fetchrow(
        "SELECT b.id, b.days, b.source, x.row FROM jarvis_backtests b,"
        " jsonb_array_elements(b.rows) x(row)"
        " WHERE b.status = 'done' AND b.finished_at >= $3 AND $2 = ANY(b.symbols)"
        " AND x.row->>'strategy' = $1 AND x.row->>'symbol' = $2"
        " AND x.row->>'verdict' <> 'no data' ORDER BY b.id DESC LIMIT 1",
        key,
        symbol,
        now - timedelta(days=LAB_MAX_AGE_D),
    )
    if r is None:
        return None
    row = r["row"]
    if isinstance(row, str):
        import json

        row = json.loads(row)
    if row.get("verdict") != "losing" or not (row.get("h1", 0) < 0 and row.get("h2", 0) < 0):
        return None
    return (
        f"lab verdict: {row.get('label') or key} lost on {symbol} in backtest #{r['id']}"
        f" ({r['days']} days, {r['source']}): {row.get('avg_r', 0):+.2f}R over"
        f" {row.get('trades')} trades, both halves losing (paused until a run says otherwise)"
    )


Plan = tuple[float, float, float]  # entry, stop, target


async def log_block(
    pool: Any, strategy: str, mode: str, symbol: str, side: str, reason: str, plan: Plan,
    now: datetime,
) -> None:  # fmt: skip
    """Record a blocked signal (once per signal) to score what the guard saved or missed."""
    entry, stop, target = plan
    if not (entry and stop and target):
        return
    await pool.execute(
        "INSERT INTO entry_blocks (ts, strategy, mode, symbol, side, guard, reason, entry,"
        " stop_loss, take_profit) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)"
        " ON CONFLICT DO NOTHING",
        now, strategy, mode, symbol, side, reason.split(":")[0], reason,
        Decimal(str(entry)), Decimal(str(stop)), Decimal(str(target)),
    )  # fmt: skip


async def resolve_blocks(pool: Any, now: datetime) -> int:
    """Score open blocked signals against the 1m candles since: the stop first (also when one
    candle touches both) = 'sl' (a loss saved), the target = 'tp' (a winner missed); neither in
    RESOLVE_H hours = 'none'."""
    rows = await pool.fetch(
        "SELECT id, ts, symbol, side, stop_loss, take_profit FROM entry_blocks"
        " WHERE outcome IS NULL AND ts < $1 ORDER BY ts LIMIT 200",
        now - timedelta(minutes=2),
    )
    done = 0
    for r in rows:
        buy = r["side"] == "buy"
        end = min(now, r["ts"] + timedelta(hours=RESOLVE_H))
        hit = await pool.fetchrow(
            "SELECT ts, CASE WHEN (CASE WHEN $5 THEN low <= $3 ELSE high >= $3 END) THEN 'sl'"
            " ELSE 'tp' END AS o FROM candles WHERE symbol = $1 AND resolution = '1m'"
            " AND ts >= date_trunc('minute', $2::timestamptz) AND ts < $6"
            " AND (CASE WHEN $5 THEN low <= $3 OR high >= $4 ELSE high >= $3 OR low <= $4 END)"
            " ORDER BY ts LIMIT 1",
            r["symbol"], r["ts"], r["stop_loss"], r["take_profit"], buy, end,
        )  # fmt: skip
        if hit is not None:
            outcome = hit["o"]
        elif now - r["ts"] >= timedelta(hours=RESOLVE_H):
            outcome = "none"
        else:
            continue
        await pool.execute(
            "UPDATE entry_blocks SET outcome = $2, resolved_at = $3 WHERE id = $1",
            r["id"], outcome, now,
        )  # fmt: skip
        done += 1
    return done


async def block_stats(pool: Any, days: int = 30) -> list[dict[str, Any]]:
    """Per guard and symbol: signals blocked, losses saved (stop first), winners missed."""
    rows = await pool.fetch(
        "SELECT guard, symbol, count(*) AS blocked,"
        " count(*) FILTER (WHERE outcome = 'sl') AS saved,"
        " count(*) FILTER (WHERE outcome = 'tp') AS missed,"
        " count(*) FILTER (WHERE outcome = 'none') AS neither,"
        " count(*) FILTER (WHERE outcome IS NULL) AS pending"
        " FROM entry_blocks WHERE ts >= now() - make_interval(days => $1)"
        " GROUP BY guard, symbol ORDER BY guard, symbol",
        days,
    )
    return [dict(r) for r in rows]


async def entry_block(
    pool: Any,
    lim: RiskLimits,
    strategy: str,
    mode: str,
    now: datetime,
    symbol: str | None = None,
    side: str | None = None,
    plan: Plan | None = None,
) -> str | None:
    """Why an automated entry must wait, or None. Paper takes every trade it can (more data,
    no money at risk): the news blackout (its fills there would be unreal) and the side guard
    (don't keep fighting the move) apply, not the circuit breaker."""
    blocked = await news_blackout(pool, lim, now)
    if not blocked and symbol and side:
        blocked = await side_guard(pool, symbol, side, now)
    if not blocked and symbol:
        blocked = await lab_guard(pool, strategy, symbol, now)
    if not blocked and mode != "paper":
        blocked = await circuit_breaker(pool, lim, strategy, mode, now)
    if blocked and plan and symbol and side:
        await log_block(pool, strategy, mode, symbol, side, blocked, plan, now)
    return blocked
