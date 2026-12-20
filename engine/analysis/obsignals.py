"""OB zones signals for manual trading (chart markers and alerts), and the value area.

The OB zones strategy's own rules (engine/strategies/mtf.py, registry OB_ZONES_7M_DEFAULTS:
4h EMA 50/200 trend, 30m order-block zones, a strong rejection candle, the 3-day value area),
evaluated on `minutes` candles (7 by default: the owner's manual chart). Each signal comes with
its entry (the candle's close), the strategy's stop and two probable targets, 2R and 4R. These
are ideas for placing orders by hand: nothing here trades.

Near misses: every other first rejection from a 30m order block, buy or sell, whatever the 4h
trend, with the reason the strategy skipped it (against the trend, a weak close, outside the
value area, a wide stop). Shown grey on the chart and sent to the missed-ideas channel.

The value area: where price spent 70 % of its time over the last 3 days (30m profile): VAL,
VAH and the POC (the most visited price).
"""

from __future__ import annotations

import asyncio
import bisect
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis.confluence import ATR_N, STOP_ATR, confluence
from engine.analysis.frvp import frvp_series, poc_retests
from engine.strategies.bayes import BayesSettings, OrderBlock, compute_bayes
from engine.strategies.data import load_1m
from engine.strategies.mtf import VA_SHARE, VA_STEP, MtfParams, evaluate, zone_at
from engine.strategies.registry import OB_ZONES_7M_DEFAULTS
from engine.strategies.ta import Bar, atr, isna, resample

WARMUP_DAYS = 36  # the 4h EMA 200 needs ~33 days
_CACHE: dict[tuple[str, int], tuple[float, int, dict[str, Any]]] = {}


def value_area_levels(bars: list[Bar]) -> dict[str, float] | None:
    """VAL / VAH / POC of these (30m) bars: TPO count per 0.1 % level, 70 % around the POC."""
    if len(bars) < 40:
        return None
    step = bars[-1].close * VA_STEP
    count: dict[int, int] = {}
    for b in bars:
        for k in range(int(b.low // step), int(b.high // step) + 1):
            count[k] = count.get(k, 0) + 1
    total = sum(count.values())
    poc = max(count, key=lambda k: count[k])
    lo = hi = poc
    acc = count[poc]
    while acc < VA_SHARE * total:
        up, dn = count.get(hi + 1, 0), count.get(lo - 1, 0)
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    return {"val": round(lo * step, 1), "vah": round((hi + 1) * step, 1),
            "poc": round((poc + 0.5) * step, 1)}  # fmt: skip


async def has_mark(pool: Any, symbol: str) -> bool:
    return bool(
        await pool.fetchval(
            "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark"
            " AND ts > now() - interval '1 day' LIMIT 1",
            symbol,
        )
    )


def zone_touches(
    ltf: list[Bar], zone: list[Bar], p: MtfParams, minutes: int
) -> list[tuple[int, int, float, OrderBlock, float]]:
    """Every first rejection from a 30m order block, either side and whatever the trend: the
    candle reaches into the zone (a wick at most 1 ATR past it) and closes back outside, on the
    rejection side. (bar index, side, stop, zone, ATR); one per zone."""
    zb = compute_bayes(zone, BayesSettings(ob_len=p.ob_len))
    zat = zone_at(ltf, zone, minutes, p.zone_minutes)
    za = atr(zone, p.atr_len)
    seen: set[tuple[int, int]] = set()
    out = []
    for i, b in enumerate(ltf):
        k = zat[i]
        if k < 0 or isna(za[k]) or za[k] <= 0:
            continue
        av, c = za[k], b.close
        for side in (1, -1):
            z = (zb.demand if side == 1 else zb.supply)[k]
            if z is None or (side, z.loc) in seen:
                continue
            if not 0 < (b.time - z.loc) // (p.zone_minutes * 60) <= p.ob_max_age_bars:
                continue
            if side == 1:
                tapped = b.low <= z.top and c > z.top and b.low >= z.btm - av
            else:
                tapped = b.high >= z.btm and c < z.btm and b.high <= z.top + av
            if not tapped:
                continue
            seen.add((side, z.loc))
            stop = (z.btm if side == 1 else z.top) - side * p.stop_atr * av
            floor = max(p.min_stop_atr * av, c * p.min_stop_pct / 100)
            if (c - stop) * side < floor:
                stop = c - side * floor
            out.append((i, side, stop, z, av))
    return out


def _skipped_because(
    b: Bar,
    side: int,
    trend: int,
    stop: float,
    av: float,
    va: dict[str, float] | None,
    p: MtfParams,
) -> str:
    """Why the OB zones strategy didn't take this rejection (its filters, in plain words)."""
    why = []
    if trend != side:
        why.append("against the 4h trend" if trend else "no clear 4h trend")
    rng = b.high - b.low
    if (b.close <= b.open) if side == 1 else (b.close >= b.open):
        why.append("the candle closed the wrong colour")
    elif rng <= 0 or ((b.close - b.low) if side == 1 else (b.high - b.close)) < 0.6 * rng:
        why.append("weak close (not in the candle's last 40 %)")
    if abs(b.close - stop) > p.max_stop_atr * av:
        why.append("stop too wide")
    if va is None or not va["val"] <= b.close <= va["vah"]:
        why.append("entry outside the 3-day value area")
    return ", ".join(why) or "another strategy rule (zone already traded or limits)"


REV_LEFT, REV_RIGHT = 4, 2  # a 30m swing: beats 4 candles before it, 2 after (1 h later)


def reversals(z30: list[Bar], since: float) -> list[dict[str, Any]]:
    """30m trend reversals (a change of character): in a downtrend (the last two confirmed
    swing highs and the last two swing lows both lower) a 30m candle closes above the last
    lower high: a possible reversal up; in an uptrend a close below the last higher low: a
    possible reversal down. Entry the close, stop beyond the extreme since that swing, 2R / 4R
    targets. Once per swing. Closed candles only."""
    n = len(z30)
    highs: list[int] = []
    lows: list[int] = []
    used: set[int] = set()
    out = []

    def pivot(p: int, high: bool) -> bool:
        v = z30[p].high if high else -z30[p].low
        for q in range(p - REV_LEFT, p + REV_RIGHT + 1):
            w = z30[q].high if high else -z30[q].low
            if q != p and (w > v or (q < p and w == v)):
                return False
        return True

    for m in range(REV_LEFT + REV_RIGHT, n):
        p = m - REV_RIGHT  # confirmed as of candle m
        if p >= REV_LEFT:
            if pivot(p, True):
                highs.append(p)
            if pivot(p, False):
                lows.append(p)
        if len(highs) < 2 or len(lows) < 2:
            continue
        h1, h2, l1, l2 = highs[-2], highs[-1], lows[-2], lows[-1]
        b = z30[m]
        down = z30[h2].high < z30[h1].high and z30[l2].low < z30[l1].low
        up = z30[h2].high > z30[h1].high and z30[l2].low > z30[l1].low
        side = 0
        if down and h2 not in used and b.close > z30[h2].high:
            side, key = 1, h2
            stop = min(x.low for x in z30[h2 : m + 1])
        elif up and l2 not in used and b.close < z30[l2].low:
            side, key = -1, l2
            stop = max(x.high for x in z30[l2 : m + 1])
        if not side:
            continue
        used.add(key)
        if b.time < since:
            continue
        r = abs(b.close - stop)
        if r <= 0:
            continue
        lvl = z30[key].high if side == 1 else z30[key].low
        out.append({
            "time": b.time, "close_time": b.time + 1800,
            "side": "buy" if side == 1 else "sell", "entry": round(b.close, 1),
            "stop": round(stop, 1), "risk_points": round(r, 1),
            "target_2r": round(b.close + side * 2 * r, 1),
            "target_4r": round(b.close + side * 4 * r, 1),
            "status": "reversal",
            "why": (
                f"30m downtrend (lower highs, lower lows) broken: closed above the last lower"
                f" high {lvl:,.1f}"
                if side == 1
                else f"30m uptrend (higher highs, higher lows) broken: closed below the last"
                f" higher low {lvl:,.1f}"
            ),
            "level": round(lvl, 1),
            "zone": None,
        })  # fmt: skip
    return out


# What to do at a zone, by the 4h trend (the chart's "? Guide"): (trend, zone, move) ->
# (what it means, what to do). move: "reject" (tests it and is pushed back) / "break" (closes
# through it).
ZONE_GUIDE: dict[tuple[str, str, str], tuple[str, str]] = {
    ("down", "supply", "reject"): ("the down trend holds", "SELL (the best trade)"),
    ("down", "supply", "break"): (
        "supply broken, now demand: the down trend may be turning",
        "no sell; wait: a retest from above that holds -> BUY? (reversal, own risk)",
    ),
    ("down", "demand", "reject"): (
        "a bounce against the trend",
        "no buy; wait to SELL the bounce at supply or the LH line",
    ),
    ("down", "demand", "break"): (
        "demand broken, now supply: the down trend goes on",
        "SELL on a retest from below that is rejected",
    ),
    ("up", "demand", "reject"): ("the up trend holds", "BUY (the best trade)"),
    ("up", "demand", "break"): (
        "demand broken, now supply: the up trend may be turning",
        "no buy; wait: a retest from below that is rejected -> SELL? (reversal, own risk)",
    ),
    ("up", "supply", "reject"): (
        "a pullback against the trend",
        "no sell; wait to BUY the dip at demand or the HL line",
    ),
    ("up", "supply", "break"): (
        "supply broken, now demand: the up trend goes on",
        "BUY on a retest from above that holds",
    ),
}

# Trend reversals (30m structure): (old trend, event) -> (what it means, what to do).
REVERSAL_GUIDE: dict[tuple[str, str], tuple[str, str]] = {
    ("down", "reversal"): (
        "closed above the last lower high: the down trend may be turning up",
        "no new sells; wait for the retest of the broken high",
    ),
    ("down", "retest"): ("the retest of the broken high held: reversal confirmed", "PROBABLE BUY"),
    ("down", "failed"): (
        "closed back below the broken high: a false break",
        "the down trend goes on: SELL",
    ),
    ("up", "reversal"): (
        "closed below the last higher low: the up trend may be turning down",
        "no new buys; wait for the retest of the broken low",
    ),
    ("up", "retest"): ("the retest of the broken low held: reversal confirmed", "PROBABLE SELL"),
    ("up", "failed"): (
        "closed back above the broken low: a false break",
        "the up trend goes on: BUY",
    ),
}


def guide_row(trend: str, zone: str, move: str) -> dict[str, str] | None:
    """The zones guide's row for this case (no clear trend: no row)."""
    row = ZONE_GUIDE.get((trend, zone, move))
    if not row:
        return None
    return {"table": "zones", "trend": trend, "zone": zone, "move": move,
            "means": row[0], "do": row[1]}  # fmt: skip


def reversal_row(trend: str, event: str) -> dict[str, str]:
    means, do = REVERSAL_GUIDE[(trend, event)]
    return {"table": "reversal", "trend": trend, "move": event, "means": means, "do": do}


def zone_breaks(
    ltf: list[Bar], zone: list[Bar], p: MtfParams, minutes: int
) -> list[tuple[int, str, OrderBlock]]:
    """A candle closing through a 30m zone (supply: above its top; demand: below its
    bottom) after the one before closed short of that edge: (bar, "supply"/"demand", zone).
    Once per zone."""
    zb = compute_bayes(zone, BayesSettings(ob_len=p.ob_len))
    zat = zone_at(ltf, zone, minutes, p.zone_minutes)
    seen: set[tuple[str, int]] = set()
    out = []
    for i in range(1, len(ltf)):
        k = zat[i]
        if k < 0:
            continue
        b, prev = ltf[i], ltf[i - 1]
        for kind, z in (("supply", zb.supply[k]), ("demand", zb.demand[k])):
            if z is None or (kind, z.loc) in seen or z.loc >= b.time:
                continue
            if (kind == "supply" and b.close > z.top >= prev.close) or (
                kind == "demand" and b.close < z.btm <= prev.close
            ):
                seen.add((kind, z.loc))
                out.append((i, kind, z))
    return out


RETEST_HOURS = 24  # a missed idea's retest counts this long after it
RETEST_TOL = 0.001  # "at the level": within 0.1 %
MIN_STOP_PCT = 0.003  # a retest stop at least 0.3 % away (noise)


def retests(
    ltf: list[Bar],
    parents: list[dict[str, Any]],
    minutes: int,
    buffer_at: Callable[[int], float] | None = None,
) -> list[dict[str, Any]]:
    """The retest of each missed idea (a near miss from a zone, or a trend reversal): price
    moves away from the level, comes back to it and a candle closes back on the idea's side,
    in the idea's colour: a probable BUY / SELL, stronger than the first touch. The zone (near
    miss) or the broken swing level (reversal) is the level; a close through its far side
    first cancels it. Stop beyond the retest's extreme and, for a zone, beyond its far side,
    plus `buffer_at(time)` (0.2 x the 30m ATR then); 2R / 4R. One per idea, within 24 h."""
    times = [b.time for b in ltf]
    out = []
    for p in parents:
        side = 1 if p["side"] == "buy" else -1
        if p.get("status") == "reversal":
            lvl = float(p["level"])
            top, btm = lvl * (1 + RETEST_TOL), lvl * (1 - RETEST_TOL)
            what = f"the broken {'lower high' if side == 1 else 'higher low'} {lvl:,.1f}"
        elif p.get("zone"):
            top, btm = float(p["zone"]["top"]), float(p["zone"]["btm"])
            what = f"the {'demand' if side == 1 else 'supply'} zone {btm:,.1f} to {top:,.1f}"
            if p.get("status") == "break":
                was = "supply" if side == 1 else "demand"
                what = f"the broken {was} zone {btm:,.1f} to {top:,.1f}"
        else:
            continue
        start = bisect.bisect_left(times, p["close_time"])
        end = p["close_time"] + RETEST_HOURS * 3600
        away = False
        extreme = None
        for k in range(start, len(ltf)):
            b = ltf[k]
            if b.time + minutes * 60 > end:
                break
            # through the far side: the level failed (a reversal: a false break, the trend
            # goes on)
            if (
                (b.close < btm * (1 - RETEST_TOL))
                if side == 1
                else (b.close > top * (1 + RETEST_TOL))
            ):
                if p.get("status") == "reversal":
                    out.append(_failed(p, b, minutes))
                break
            if not away:
                away = b.low > top if side == 1 else b.high < btm
                continue
            touched = b.low <= top if side == 1 else b.high >= btm
            if touched:  # the retest's low (buy) / high (sell) so far: the stop goes beyond it
                v = b.low if side == 1 else b.high
                if extreme is None or (v - extreme) * side < 0:
                    extreme = v
            if extreme is None:
                continue
            held = (
                (b.close > top and b.close > b.open)
                if side == 1
                else (b.close < btm and b.close < b.open)
            )
            if not held:
                continue
            entry = b.close
            far = extreme
            if p.get("zone") and p.get("status") != "reversal":  # beyond the whole zone
                far = min(extreme, btm) if side == 1 else max(extreme, top)
            buf = buffer_at(b.time) if buffer_at else 0.0
            stop = far * (1 - RETEST_TOL) - buf if side == 1 else far * (1 + RETEST_TOL) + buf
            if abs(entry - stop) < entry * MIN_STOP_PCT:
                stop = entry - side * entry * MIN_STOP_PCT
            r = abs(entry - stop)
            after = {"reversal": "trend reversal", "break": "zone break"}.get(
                p.get("status", ""), "near miss"
            )
            out.append({
                "time": b.time, "close_time": b.time + minutes * 60,
                "side": p["side"], "entry": round(entry, 1), "stop": round(stop, 1),
                "risk_points": round(r, 1),
                "target_2r": round(entry + side * 2 * r, 1),
                "target_4r": round(entry + side * 4 * r, 1),
                "trend": p.get("trend", "none"), "status": "retest",
                "why": f"retest of {what} held: closed back {'above' if side == 1 else 'below'}"
                f" it at {entry:,.1f}",
                "after": after, "parent_time": p["time"], "zone": p.get("zone"),
                "level": p.get("level"), "value_area_then": None,
                "guide": (
                    reversal_row("down" if side == 1 else "up", "retest")
                    if after == "trend reversal"
                    else p.get("guide")
                ),
            })  # fmt: skip
            break
    return out


def _failed(p: dict[str, Any], b: Bar, minutes: int) -> dict[str, Any]:
    """A trend reversal whose broken level gave way again: a false break, the old trend
    goes on (a trade in its direction, stop beyond the reversal's extreme)."""
    side = -1 if p["side"] == "buy" else 1  # back with the old trend
    entry = b.close
    stop = float(p["level"]) * (1 - side * 0.002)  # beyond the level that gave way
    if (entry - stop) * side < entry * MIN_STOP_PCT:
        stop = entry - side * entry * MIN_STOP_PCT
    r = abs(entry - stop)
    old = "down" if side == -1 else "up"
    return {
        "time": b.time, "close_time": b.time + minutes * 60,
        "side": "buy" if side == 1 else "sell", "entry": round(entry, 1),
        "stop": round(stop, 1), "risk_points": round(r, 1),
        "target_2r": round(entry + side * 2 * r, 1),
        "target_4r": round(entry + side * 4 * r, 1),
        "trend": p.get("trend", "none"), "status": "failed",
        "why": f"the reversal failed: closed back {'below' if side == -1 else 'above'}"
        f" {float(p['level']):,.1f} at {entry:,.1f}: a false break, the {old} trend goes on",
        "after": "trend reversal", "parent_time": p["time"], "zone": None,
        "level": p.get("level"), "value_area_then": None,
        "guide": reversal_row(old, "failed"),
    }  # fmt: skip


def signals_from(one: list[Bar], minutes: int, days: float) -> dict[str, Any]:
    p = replace(OB_ZONES_7M_DEFAULTS, ltf_minutes=minutes)
    ltf = resample(one, minutes)
    if ltf and ltf[-1].time + minutes * 60 > one[-1].time + 60:
        ltf = ltf[:-1]  # the forming candle: never signal on it
    htf = resample(one, p.htf_minutes)
    zone = resample(one, p.zone_minutes)
    ev = evaluate(ltf, htf, p, zone)
    since = one[-1].time - days * 86400
    zb = compute_bayes(zone, BayesSettings(ob_len=p.ob_len))
    zat = zone_at(ltf, zone, minutes, p.zone_minutes)

    def va_then(i: int) -> dict[str, float] | None:
        close_t = ltf[i].time + minutes * 60
        return value_area_levels([b for b in zone if b.time + 1800 <= close_t][-144:])

    # (bar, side, stop, zone, why): the strategy's ideas, then every other zone rejection
    picks: dict[int, tuple[int, float, OrderBlock | None, str | None]] = {}
    idea_zones: set[tuple[int, int]] = set()
    for i, s in enumerate(ev.signals):
        if s is not None and ltf[i].time >= since:
            k = zat[i]
            ob = (zb.demand if s.side == 1 else zb.supply)[k] if k >= 0 else None
            picks[i] = (s.side, s.stop, ob, None)
            if ob:
                idea_zones.add((s.side, ob.loc))
    for i, side, stop, zt, av in zone_touches(ltf, zone, p, minutes):
        if i in picks or ltf[i].time < since or (side, zt.loc) in idea_zones:
            continue
        reason = _skipped_because(ltf[i], side, ev.htf_trend[i], stop, av, va_then(i), p)
        picks[i] = (side, stop, zt, reason)
    out: list[dict[str, Any]] = []
    for i in sorted(picks):
        side, stop, ob, why = picks[i]
        entry = ltf[i].close
        r = abs(entry - stop)
        out.append({
            "time": ltf[i].time, "close_time": ltf[i].time + minutes * 60,
            "side": "buy" if side == 1 else "sell", "entry": round(entry, 1),
            "stop": round(stop, 1), "risk_points": round(r, 1),
            "target_2r": round(entry + side * 2 * r, 1),
            "target_4r": round(entry + side * 4 * r, 1),
            "trend": "up" if ev.htf_trend[i] == 1 else "down" if ev.htf_trend[i] == -1 else "none",
            # "idea": every rule met; "filtered": price rejected from a zone but the strategy
            # skipped it (counter-trend, weak close, value area...): a near miss, own risk
            "status": "idea" if why is None else "filtered",
            "why": why,
            "guide": guide_row(
                "up" if ev.htf_trend[i] == 1 else "down" if ev.htf_trend[i] == -1 else "none",
                "demand" if side == 1 else "supply",
                "reject",
            ),
            # the 30m order block price came back to and was rejected from
            "zone": {"top": round(ob.top, 1), "btm": round(ob.btm, 1), "since": ob.loc}
            if ob else None,
            "value_area_then": va_then(i),
        })  # fmt: skip
    closed30 = [b for b in zone if b.time + 1800 <= one[-1].time + 60]
    for rv in reversals(closed30[-400:], since):
        i = bisect.bisect_right([b.time for b in ltf], rv["close_time"] - minutes * 60) - 1
        t = ev.htf_trend[i] if 0 <= i < len(ev.htf_trend) else 0
        rv["trend"] = "up" if t == 1 else "down" if t == -1 else "none"
        rv["value_area_then"] = value_area_levels(
            [b for b in zone if b.time + 1800 <= rv["close_time"]][-144:]
        )
        rv["guide"] = reversal_row("down" if rv["side"] == "buy" else "up", "reversal")
        out.append(rv)
    # zones closed through: the zone flips (broken supply acts as demand and the other way)
    for i, kind, z in zone_breaks(ltf, zone, p, minutes):
        if ltf[i].time < since:
            continue
        t = ev.htf_trend[i]
        tr = "up" if t == 1 else "down" if t == -1 else "none"
        side = 1 if kind == "supply" else -1  # the trade a retest of the flipped zone gives
        b = ltf[i]
        out.append({
            "time": b.time, "close_time": b.time + minutes * 60,
            "side": "buy" if side == 1 else "sell", "entry": round(b.close, 1),
            "stop": round(z.btm if side == 1 else z.top, 1), "risk_points": 0.0,
            "target_2r": 0.0, "target_4r": 0.0, "trend": tr, "status": "break",
            "why": f"a {minutes}m candle closed {'above' if side == 1 else 'below'} the {kind}"
            f" zone {z.btm:,.1f} to {z.top:,.1f} at {b.close:,.1f}: it now acts as"
            f" {'demand' if side == 1 else 'supply'}",
            "zone": {"top": round(z.top, 1), "btm": round(z.btm, 1), "since": z.loc},
            "zone_kind": kind, "value_area_then": None,
            "guide": guide_row(tr, kind, "break"),
        })  # fmt: skip
    # the retest of a missed idea: a stronger, probable BUY / SELL
    a30 = atr(zone, ATR_N)
    z_times = [b.time for b in zone]

    def buffer_at(t: int) -> float:  # 0.2 x the ATR of the last closed 30m candle at t
        j = bisect.bisect_right(z_times, t - 1800) - 1
        return STOP_ATR * a30[j] if j >= 0 and not isna(a30[j]) else 0.0

    out += retests(
        ltf, [x for x in out if x["status"] in ("filtered", "reversal", "break")], minutes,
        buffer_at,
    )  # fmt: skip
    # FRVP 1 (the chart's automatic profile of the last big swing) at each 30m close since the
    # window: its POC retests, and its POC as one of the confluence levels
    k0 = max(0, bisect.bisect_left([b.time for b in closed30], since - 3600))
    fr = frvp_series(closed30, resample(one, 15), from_k=k0)
    out += poc_retests(ltf, minutes, closed30, fr, ev.htf_trend, since)
    # confluence: the indicators' checklist on each closed 30m candle (probable BUY / SELL)
    sub = closed30[-400:]
    off = len(closed30) - len(sub)
    ltf_times = [b.time for b in ltf]

    def trend_at(k: int) -> int:
        i = bisect.bisect_right(ltf_times, sub[k].time + 1800 - minutes * 60) - 1
        return ev.htf_trend[i] if 0 <= i < len(ev.htf_trend) else 0

    out += confluence(
        sub,
        trend_at,
        lambda k: (zb.demand[k + off], zb.supply[k + off]),
        lambda k: value_area_levels(list(sub[max(0, k - 143) : k + 1])),
        since,
        frvp_poc_at=lambda k: fr[k + off]["poc"] if fr[k + off] else None,
    )
    out.sort(key=lambda x: int(x["close_time"]))
    z30 = closed30[-144:]
    trend = ev.htf_trend[-1] if ev.htf_trend else 0
    return {
        "minutes": minutes,
        "trend": "up" if trend == 1 else "down" if trend == -1 else "none",
        "value_area": value_area_levels(z30),
        "signals": out,
        "last_bar": ltf[-1].time if ltf else None,
    }


async def ob_signals(
    pool: Any, symbol: str, minutes: int = 7, days: float = 5, *, now: float | None = None
) -> dict[str, Any]:
    """Signals of the last `days` days on `minutes` candles, the 4h trend now and the value
    area. Cached until a new 1m candle is stored (the chart polls; the alert checks)."""
    latest = await pool.fetchval(
        "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'", symbol
    )
    key = (symbol, minutes)
    stamp = int(latest.timestamp()) if latest else 0
    hit = _CACHE.get(key)
    if hit and hit[1] == stamp and time.monotonic() - hit[0] < 600 and hit[2]["days"] >= days:
        return hit[2]
    since = datetime.fromtimestamp(now or time.time(), UTC) - timedelta(days=WARMUP_DAYS + days)
    one = await load_1m(pool, symbol, since, mark=await has_mark(pool, symbol))
    if len(one) < 1440 * 30:
        res: dict[str, Any] = {"minutes": minutes, "trend": "none", "value_area": None,
                               "signals": [], "last_bar": None, "days": days,
                               "note": "needs about 36 days of 1m candles (backfill)"}  # fmt: skip
    else:
        # last 1m is forming; off the event loop: this is a second or so of pure CPU
        res = {**(await asyncio.to_thread(signals_from, one[:-1], minutes, days)), "days": days}
    _CACHE[key] = (time.monotonic(), stamp, res)
    return res
