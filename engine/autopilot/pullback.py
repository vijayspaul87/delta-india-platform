"""Pullback setups on 15m candles, with the key levels learned from past prices (levels.py).

In a 4h trend the market moves in an impulse, then pulls back, then (usually) carries on:
- "pullback" (with the trend): a strong, visible pullback (at least 1.5 ATR deep, 30-80% of
  the last impulse) that reaches a strong key level or the 50-62% zone of the impulse and closes
  with a rejection (a strong close back in the trend's direction). Entry at the close, stop
  beyond the pullback's extreme; skipped when a strong level stands in the way before 1.5R.
- "countertrend" (the pullback itself): a momentum candle against the trend (1.5+ ATR range,
  closing in its far quarter) that closes through a strong key level. Entry at the close, stop
  back beyond the broken level, target the next strong level or the 62% zone (at most the
  book's target, at least 1.5R). Riskier: the autopilot only takes it when the replay of the
  last 90 days says it pays (history()).

history() replays both setups on past 1m candles with the levels known at the time (rebuilt
each day from the 60 days before it), the 4h trend of the live autopilot and the book's stop /
target rules: the evidence the nightly review stores per setup.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from engine.autopilot.levels import Level, find_levels, last_atr, level_text, nearest
from engine.autopilot.policy import Live, fees_r, manage_bar, plan_trade
from engine.autopilot.profiles import Exits, Profile
from engine.strategies.mtf import htf_trend_series
from engine.strategies.registry import OB_ZONES_7M_DEFAULTS
from engine.strategies.ta import Bar, atr, isna, resample

TF = 15  # minutes
LOOKBACK = 32  # bars to find the impulse's extreme (8 h)
MIN_DEPTH_ATR = 1.5  # a "strong, visible" pullback
CT_MOMENTUM_ATR = 1.5  # counter-trend: the candle's range
MIN_ROOM_R = 1.5
SETUP_NAMES = {"pullback": "Trend pullback", "countertrend": "Counter-trend pullback"}


def trend_at(one: Sequence[Bar], bars: Sequence[Bar], minutes: int) -> list[int]:
    """The live autopilot's 4h trend (EMA 50/200 rule) known at each bar's close."""
    p = OB_ZONES_7M_DEFAULTS
    htf = resample(one, p.htf_minutes)
    tr = htf_trend_series(htf, p)
    out, j = [], -1
    for b in bars:
        close_t = b.time + minutes * 60
        while j + 1 < len(htf) and htf[j + 1].time + p.htf_minutes * 60 <= close_t:
            j += 1
        out.append(tr[j] if j >= 0 else 0)
    return out


def _fmt(v: float) -> str:
    return f"{v:,.1f}"


def detect(
    bars: Sequence[Bar],
    i: int,
    trend: int,
    levels: Sequence[Level],
    a: float,
    tp_r: float = 3.0,
) -> dict[str, Any] | None:
    """A pullback signal on closed bar i (oldest first), or None."""
    if trend == 0 or i < LOOKBACK + 2 or not a:
        return None
    b = bars[i]
    d = trend
    win = bars[i - LOOKBACK : i]
    trend_s = "up" if d == 1 else "down"
    # the impulse's extreme and where the impulse started
    if d == 1:
        h = max(range(len(win)), key=lambda k: win[k].high)
        top = win[h].high
        start = min(x.low for x in bars[max(0, i - 2 * LOOKBACK) : i - LOOKBACK + h + 1])
        after = [*win[h:], b]
        ext = min(x.low for x in after)  # the pullback's low so far
        ext_k = max(k for k, x in enumerate(after) if x.low == ext)
        impulse, depth = top - start, top - ext
    else:
        h = min(range(len(win)), key=lambda k: win[k].low)
        top = win[h].low
        start = max(x.high for x in bars[max(0, i - 2 * LOOKBACK) : i - LOOKBACK + h + 1])
        after = [*win[h:], b]
        ext = max(x.high for x in after)
        ext_k = max(k for k, x in enumerate(after) if x.high == ext)
        impulse, depth = start - top, ext - top
    if impulse <= 0 or len(after) < 3:
        return None
    retrace = depth / impulse
    rng = b.high - b.low
    base = {"time": b.time, "close_time": b.time + TF * 60, "entry": round(b.close, 2),
            "trend": trend_s, "depth_atr": round(depth / a, 2),
            "retrace_pct": round(retrace * 100)}  # fmt: skip

    # --- with the trend: the pullback held at a level and closed strong
    if depth >= MIN_DEPTH_ATR * a and 0.3 <= retrace <= 0.8 and ext_k >= len(after) - 3:
        lv = nearest(levels, ext + d * a * 0.25, "below" if d == 1 else "above")
        at_level = lv is not None and abs(lv.price - ext) <= 0.5 * a
        in_zone = 0.45 <= retrace <= 0.65
        strong_close = rng > 0 and (
            (b.close - b.low) / rng >= 0.6 if d == 1 else (b.high - b.close) / rng >= 0.6
        ) and (b.close > b.open if d == 1 else b.close < b.open)  # fmt: skip
        if (at_level or in_zone) and strong_close:
            stop = ext - d * 0.25 * a
            risk = abs(b.close - stop)
            block = nearest(levels, b.close, "above" if d == 1 else "below")
            if block is not None and risk > 0 and abs(block.price - b.close) < MIN_ROOM_R * risk:
                return None  # a strong level in the way before 1.5R
            where = (
                f"{'support' if d == 1 else 'resistance'} {level_text(lv)}"
                if at_level and lv
                else f"the {base['retrace_pct']}% zone of the move"
            )
            return {
                **base, "side": "buy" if d == 1 else "sell", "stop": round(stop, 2),
                "status": "pullback", "level": round(lv.price, 2) if at_level and lv else None,
                "why": f"{trend_s} trend: pullback of {depth / a:.1f} ATR"
                       f" ({base['retrace_pct']}% of the move) held at {where} and closed strong",
            }  # fmt: skip

    # --- against the trend: a momentum candle through a strong level (the pullback itself)
    if depth >= 1.0 * a and retrace <= 0.55 and rng >= CT_MOMENTUM_ATR * a:
        far = (b.close - b.low) / rng <= 0.25 if d == 1 else (b.high - b.close) / rng <= 0.25
        prev = bars[i - 1]
        broken = [
            lv
            for lv in levels
            if lv.strong
            and (prev.close > lv.lo and b.close < lv.lo - 0.1 * a if d == 1
                 else prev.close < lv.hi and b.close > lv.hi + 0.1 * a)
        ]  # fmt: skip
        if far and broken:
            lv = (
                max(broken, key=lambda x: x.price) if d == 1 else min(broken, key=lambda x: x.price)
            )
            stop = (max(b.high, lv.hi) if d == 1 else min(b.low, lv.lo)) + d * 0.1 * a
            risk = abs(stop - b.close)
            zone62 = top - d * 0.62 * impulse
            nxt = nearest(levels, b.close, "below" if d == 1 else "above")
            goal = (
                zone62
                if nxt is None
                else (max(nxt.price, zone62) if d == 1 else min(nxt.price, zone62))
            )
            room = (b.close - goal) * d
            if risk <= 0 or room < MIN_ROOM_R * risk:
                return None
            return {
                **base, "side": "sell" if d == 1 else "buy", "stop": round(stop, 2),
                "status": "countertrend", "level": round(lv.price, 2),
                "tp_r": round(min(tp_r, room / risk), 2),
                "why": f"{trend_s} trend pulling back hard: a {rng / a:.1f} ATR candle closed"
                       f" through {'support' if d == 1 else 'resistance'} {level_text(lv)};"
                       f" target {_fmt(goal)} (next level / 62% of the move)",
            }  # fmt: skip
    return None


def signals_now(
    one: Sequence[Bar], trend: str | None, levels: Sequence[Level], tp_r: float = 3.0, last: int = 2
) -> list[dict[str, Any]]:
    """Pullback signals on the last `last` closed 15m bars (live): `one` = 1m candles of the
    last ~2 days, `trend` = the live 4h trend."""
    bars = resample(one, TF)
    if bars and bars[-1].time + TF * 60 > one[-1].time + 60:
        bars = bars[:-1]  # the forming candle
    a_s = atr(bars, 14)
    t = {"up": 1, "down": -1}.get(trend or "", 0)
    out = []
    for i in range(max(0, len(bars) - last), len(bars)):
        a = a_s[i]
        if isna(a):
            continue
        s = detect(bars, i, t, levels, float(a), tp_r)
        if s:
            out.append(s)
    return out


def history(
    one: Sequence[Bar],
    prof: Profile,
    exits: Exits,
    tick: float,
    taker: float,
    days: int = 90,
    level_days: int = 60,
) -> dict[str, list[float]]:
    """Replay both setups on past 1m candles (oldest first): R after fees per trade, per
    setup. One trade at a time; levels rebuilt each day from the data known then."""
    if not one:
        return {}
    bars = resample(one, TF)
    h1 = resample(one, 60)
    tr = trend_at(one, bars, TF)
    a_s = atr(bars, 14)
    start = one[-1].time - days * 86400
    out: dict[str, list[float]] = {"pullback": [], "countertrend": []}
    levels: list[Level] = []
    day = -1
    busy_until = 0
    j1 = 0  # index into `one` for the trade's bars
    for i, b in enumerate(bars):
        close_t = b.time + TF * 60
        if b.time < start or close_t <= busy_until or isna(a_s[i]):
            continue
        if close_t // 86400 != day:
            day = close_t // 86400
            known = [
                x
                for x in h1
                if x.time + 3600 <= day * 86400 and x.time >= day * 86400 - level_days * 86400
            ]
            levels = find_levels(known)
        s = detect(bars, i, tr[i], levels, float(a_s[i]), exits.tp_r)
        if s is None:
            continue
        ex = Exits.from_dict({"tp_r": s["tp_r"]}, exits) if s.get("tp_r") else exits
        plan, _ = plan_trade(
            prof,
            ex,
            s["side"],
            b.close,
            float(s["stop"]),
            last_atr(bars[max(0, i - 40) : i + 1]),
            tick,
        )
        if plan is None:
            continue
        while j1 < len(one) and one[j1].time < close_t:
            j1 += 1
        path = one[j1 : j1 + ex.max_hold_min + 1]
        t = Live(s["side"], b.close, plan["stop"], plan["stop"], plan["tp"], plan["atr"] or 0.0,
                 close_t, ex)  # fmt: skip
        hit, exit_t = None, 0
        for x in path:
            hit = manage_bar(t, x.time, x.high, x.low, x.close, tick)
            if hit:
                exit_t = x.time
                break
        if hit is None:
            break  # ran out of data with the trade still open
        r = t.r_at(hit[1]) - fees_r(b.close, plan["risk_pts"], taker)
        out[s["status"]].append(round(r, 3))
        busy_until = exit_t + 60
    return out


async def replay(pool: Any, symbol: str, exits: Exits, days: int = 90) -> dict[str, Any]:
    """Run history() on the stored candles and keep the result next to each setup's
    playbook record (autopilot_playbook.hist_*). Returns {setup: stats}."""
    from datetime import UTC, datetime, timedelta

    from engine.analysis.obsignals import has_mark
    from engine.autopilot.data import product_info
    from engine.autopilot.profiles import PROFILES
    from engine.autopilot.review import stats
    from engine.strategies.data import load_1m

    prof = PROFILES[symbol]
    info = await product_info(pool, symbol)
    since = datetime.now(UTC) - timedelta(days=days + 40)  # + the 4h EMA 200's warm-up
    one = await load_1m(pool, symbol, since, mark=await has_mark(pool, symbol))
    res = history(one, prof, exits, info["tick"], info["taker"], days=days)
    out = {}
    for setup, rs in res.items():
        s = stats(rs)
        out[setup] = s
        await pool.execute(
            "INSERT INTO autopilot_playbook (symbol, setup, state, reason, hist_trades, hist_avg_r,"
            " hist_win_rate, hist_pf, hist_days, hist_at) VALUES ($1, $2, 'learning',"
            " '0 of 20 trades: still collecting', $3, $4, $5, $6, $7, now())"
            " ON CONFLICT (symbol, setup) DO UPDATE SET hist_trades = $3, hist_avg_r = $4,"
            " hist_win_rate = $5, hist_pf = $6, hist_days = $7, hist_at = now()",
            symbol, setup, s["trades"], s["avg_r"], s["win_rate"], s["pf"], days,
        )  # fmt: skip
    return out
