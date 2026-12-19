"""Confluence ideas: every closed 30m candle, a checklist for a BUY and for a SELL from the
indicators the chart shows, and a probable BUY / SELL when enough agree (an idea for a
manual order, posted to the missed-ideas channel; nothing here trades).

Checklist (weight): the 4h trend (2); the 30m EMAs 20 / 50 (1); the 30m structure, a higher
low / lower high (1); a location, required (1): a demand / supply zone, the HL / LH trend
line, the value area's low / high, or its POC; a rejection candle, required (1): the idea's
colour, closing in its outer 40 %; RSI room (1): RSI <= 65 for a buy, >= 35 for a sell; inside
the 3-day value area or at its edge (1). A probable BUY / SELL at 6 of 8 or more with both
required ones AND price inside a demand (buy) / supply (sell) zone: a trend line or a value
area level alone is not enough (the 18-19 Dec losses: sells mid-range, not from supply).
Entry the close; stop beyond the zone's far side and the candle, plus 0.2 x the 30m ATR (at
least 0.3 %); 2R / 4R. One per side per 2 hours.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from engine.strategies.ta import Bar, atr, ema, isna, rma

NEAR = 0.003  # "at" a level: within 0.3 %
MIN_SCORE = 6
MAX_SCORE = 8
COOLDOWN_BARS = 4  # 2 hours of 30m candles
MIN_STOP = 0.003
MAX_STOP = 0.015  # ideas needing a stop wider than 1.5 % are skipped
TL_LOOKBACK, TL_GAP, TL_TOL = 240, 6, 0.0015
STOP_ATR = 0.2  # the stop's buffer beyond the zone: this many 30m ATRs
ATR_N = 14


def rsi(close: Sequence[float], n: int = 14) -> list[float]:
    up = [0.0] + [max(close[i] - close[i - 1], 0.0) for i in range(1, len(close))]
    dn = [0.0] + [max(close[i - 1] - close[i], 0.0) for i in range(1, len(close))]
    ru, rd = rma(up, n), rma(dn, n)
    out = []
    for a, b in zip(ru, rd, strict=True):
        out.append(
            float("nan") if isna(a) or isna(b) else 100.0 if b == 0 else 100 - 100 / (1 + a / b)
        )
    return out


def _near(edge: float, lvl: float | None) -> bool:
    return lvl is not None and abs(edge - lvl) <= lvl * NEAR


def _px(b: Bar, high: bool) -> float:
    return b.high if high else b.low


def _swings(bk: Sequence[Bar], high: bool, upto: int) -> list[int]:
    """Swing highs (lows) confirmed by candle `upto`: beat 4 candles before, 2 after."""

    def v(i: int) -> float:
        return bk[i].high if high else -bk[i].low

    out = []
    for i in range(4, upto - 2):  # 2 candles after it, all up to `upto` (exclusive)
        if all(v(j) < v(i) or (j > i and v(j) == v(i)) for j in range(i - 4, i + 3) if j != i):
            out.append(i)
    return out


def trend_line_at(bk: Sequence[Bar], k: int, high: bool) -> float | None:
    """The chart's auto trend line (web/src/indicator/trendlines.ts) as of candle k, its value
    at k: from the 5-day extreme through the newest swing no close crossed since."""
    first = max(0, k + 1 - TL_LOOKBACK)

    def px(i: int) -> float:
        return _px(bk[i], high)

    a = first
    for i in range(first, k + 1):
        if (px(i) >= px(a)) if high else (px(i) <= px(a)):
            a = i

    def crossed(j: int) -> bool:
        s = (px(j) - px(a)) / (j - a)
        for m in range(a + 1, k + 1):
            line = px(a) + s * (m - a)
            if (bk[m].close > line * (1 + TL_TOL)) if high else (bk[m].close < line * (1 - TL_TOL)):
                return True
        return False

    for j in reversed([j for j in _swings(bk, high, k + 1) if a + TL_GAP <= j <= k]):
        if not crossed(j):
            return px(a) + (px(j) - px(a)) / (j - a) * (k - a)
    return None


def confluence(
    z30: Sequence[Bar],
    trend_at: Callable[[int], int],
    zones_at: Callable[[int], tuple[Any, Any]],
    va_at: Callable[[int], dict[str, float] | None],
    since: float,
    frvp_poc_at: Callable[[int], float | None] | None = None,
) -> list[dict[str, Any]]:
    """Probable BUY / SELL ideas on closed 30m candles from `since` on. `trend_at(k)`: the 4h
    trend at candle k's close (+1 / -1 / 0); `zones_at(k)`: (demand, supply) order blocks;
    `va_at(k)`: the 3-day value area then; `frvp_poc_at(k)`: the FRVP 1 POC then (a level
    like the value area's POC)."""
    close = [b.close for b in z30]
    e20, e50, r = ema(close, 20), ema(close, 50), rsi(close)
    a = atr(z30, ATR_N)
    out: list[dict[str, Any]] = []
    last_at: dict[int, int] = {}
    for k in range(60, len(z30)):
        b = z30[k]
        if b.time < since:
            continue
        demand, supply = zones_at(k)
        va = va_at(k)
        lh, hl = trend_line_at(z30, k, True), trend_line_at(z30, k, False)
        hs, ls = _swings(z30, True, k + 1), _swings(z30, False, k + 1)
        rng = b.high - b.low
        for side in (1, -1):
            if k - last_at.get(side, -99) < COOLDOWN_BARS:
                continue
            buy = side == 1
            edge = b.low if buy else b.high  # the candle's end that reached the level
            where = []  # (name, level beyond which the stop goes)
            z = demand if buy else supply
            in_zone = (
                z is not None and (b.low <= z.top * (1 + NEAR) and b.close > z.btm)
                if buy
                else (z is not None and b.high >= z.btm * (1 - NEAR) and b.close < z.top)
            )
            if in_zone and z is not None:
                where.append(
                    (
                        f"{'demand' if buy else 'supply'} zone {z.btm:,.0f}-{z.top:,.0f}",
                        z.btm if buy else z.top,  # its far side: the stop goes beyond the zone
                    )
                )
            line = hl if buy else lh
            if _near(edge, line):
                where.append((f"{'HL' if buy else 'LH'} trend line {line:,.0f}", line))
            if va and _near(edge, va["val"] if buy else va["vah"]):
                lvl = va["val"] if buy else va["vah"]
                where.append((f"value area {'low' if buy else 'high'} {lvl:,.0f}", lvl))
            if (
                va
                and _near(edge, va["poc"])
                and ((b.close > va["poc"]) if buy else (b.close < va["poc"]))
            ):
                where.append((f"POC {va['poc']:,.0f}", va["poc"]))
            fpoc = frvp_poc_at(k) if frvp_poc_at else None
            if (
                fpoc is not None
                and _near(edge, fpoc)
                and ((b.close > fpoc) if buy else (b.close < fpoc))
            ):
                where.append((f"FRVP POC {fpoc:,.0f}", fpoc))
            colour = (b.close > b.open) if buy else (b.close < b.open)
            outer = rng > 0 and ((b.close - b.low) if buy else (b.high - b.close)) >= 0.6 * rng
            t = trend_at(k)
            structure = (
                len(ls) >= 2 and z30[ls[-1]].low > z30[ls[-2]].low
                if buy
                else len(hs) >= 2 and z30[hs[-1]].high < z30[hs[-2]].high
            )
            emas = not isna(e50[k]) and (
                (e20[k] > e50[k] and b.close > e50[k])
                if buy
                else (e20[k] < e50[k] and b.close < e50[k])
            )
            room = not isna(r[k]) and ((r[k] <= 65) if buy else (r[k] >= 35))
            in_va = va is not None and va["val"] * (1 - NEAR) <= b.close <= va["vah"] * (1 + NEAR)
            checks = [
                (
                    "4h trend",
                    t == side,
                    "up" if t == 1 else "down" if t == -1 else "no clear trend",
                    2,
                ),
                ("30m EMAs 20 / 50", emas, f"EMA20 {e20[k]:,.0f}, EMA50 {e50[k]:,.0f}", 1),
                ("30m structure", structure, "higher low" if buy else "lower high", 1),
                ("location", bool(where), ", ".join(w[0] for w in where) or "not at a level", 1),
                (
                    "rejection candle",
                    colour and outer,
                    f"{'green' if b.close > b.open else 'red'}, closed in its"
                    f" {'top' if buy else 'bottom'} 40 %"
                    if colour and outer
                    else "no",
                    1,
                ),
                ("RSI room", room, f"RSI {r[k]:.0f}" if not isna(r[k]) else "-", 1),
                ("value area", in_va, "inside or at its edge" if in_va else "outside", 1),
            ]
            score = sum(w for _, ok, _, w in checks if ok)
            if not (in_zone and colour and outer) or score < MIN_SCORE:
                continue
            # stop beyond the zone (and every level and the candle) plus an ATR buffer
            lvl = min(w[1] for w in where) if buy else max(w[1] for w in where)
            buf = STOP_ATR * a[k] if not isna(a[k]) else 0.0
            stop = (
                min(lvl, b.low) * (1 - 0.001) - buf if buy else max(lvl, b.high) * (1 + 0.001) + buf
            )
            if abs(b.close - stop) < b.close * MIN_STOP:
                stop = b.close - side * b.close * MIN_STOP
            risk = abs(b.close - stop)
            if risk > b.close * MAX_STOP:
                continue  # a long candle: the stop would be too far for a sensible trade
            last_at[side] = k
            out.append(
                {
                    "time": b.time,
                    "close_time": b.time + 1800,
                    "side": "buy" if buy else "sell",
                    "entry": round(b.close, 1),
                    "stop": round(stop, 1),
                    "risk_points": round(risk, 1),
                    "target_2r": round(b.close + side * 2 * risk, 1),
                    "target_4r": round(b.close + side * 4 * risk, 1),
                    "trend": "up" if t == 1 else "down" if t == -1 else "none",
                    "status": "confluence",
                    "score": score,
                    "max": MAX_SCORE,
                    "checklist": [
                        {"name": n, "ok": ok, "detail": d, "weight": w} for n, ok, d, w in checks
                    ],
                    "why": f"{score}/{MAX_SCORE} agree at the " + ", ".join(w[0] for w in where),
                    "zone": None,
                    "value_area_then": va,
                }
            )
    return out
