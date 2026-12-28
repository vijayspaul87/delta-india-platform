"""Reversal patterns on the chart, on every timeframe: double and triple top / bottom (M / W), head
and shoulders and its inverse, rising and falling wedge.

Worked out from closed candles only and in time order: a pattern is complete at the close that
breaks its neckline, never drawn into the past later. Only major ones count:
- the turning points are big swings: price moved SWING x ATR(14) back from each one, so small
  wiggles inside a pattern do not hide it; all within MAX_BARS candles;
- the pattern is at least MIN_H x ATR(14) high;
- the move into it was at least LEAD x its height (there must be a trend to reverse).
Stop: beyond the last top / bottom plus 0.2 ATR. Target: the pattern's height from the neckline.

Information, not a signal: tested on years of prices these shapes did no better than entering at
random (docs/strategies/chart_patterns.md); each is shown with its own past record. Nothing trades
or alerts on them.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from engine.strategies.ta import Bar, resample

SWING = 3.0  # x ATR back from a high / low makes it a turning point
MAX_BARS = 150
LEAD = 1.5
TURNED = 1.0  # x ATR back from the last top / bottom before a shape is called forming
RISK = (0.5, 8.0)  # x ATR: a stop nearer or further than this is no usable pattern
MIN_H = 3.0  # x ATR
HOLD = 100  # candles until a pattern without a result is called over
BUFFER = 0.2  # x ATR, the stop beyond the last turning point
WARMUP = 60
CANDLES = 1500  # read for the chart
KEEP_S = 20
KEEP_MAX_S = 600  # stored candles can be corrected afterwards
FEE = 0.0005 * 1.18 * 2 + 0.0001  # both ways with GST, and a little slippage
RECORD = Path(__file__).with_name("chart_patterns.json")

NAMES = {
    "double_top": "Double top (M)",
    "double_bottom": "Double bottom (W)",
    "triple_top": "Triple top",
    "triple_bottom": "Triple bottom",
    "head_shoulders": "Head and shoulders",
    "inverse_head_shoulders": "Inverse head and shoulders",
    "rising_wedge": "Rising wedge",
    "falling_wedge": "Falling wedge",
}
FRAMES = {"1m": 1, "3m": 3, "5m": 5, "7m": 7, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "2h": 120,
          "4h": 240, "1d": 1440}  # fmt: skip
STORED = {"1h": 60, "5m": 5, "1m": 1}  # coarsest first
_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any], float]] = {}

Pivot = tuple[int, float, int]  # (candle, price, 1 high / -1 low)


def _atr(b: Sequence[Bar], n: int = 14) -> list[float]:
    out: list[float] = []
    for i, x in enumerate(b):
        pc = b[i - 1].close if i else x.open
        tr = max(x.high, pc) - min(x.low, pc)
        out.append(tr if not i else out[-1] + (tr - out[-1]) / n)
    return out


def _shape(q: list[Pivot], s: int, a: float) -> tuple[str, float, tuple[Pivot, Pivot]] | None:
    """(kind, height, the neckline's two points) of the pivots ending at a top (s = 1; mirrored
    for a bottom, s = -1), or None. Written for a top."""
    if len(q) >= 5:
        x, k1, y, k2, z = q[-5:]
        neck = (k1, k2)
        if (
            (y[1] - x[1]) * s > a
            and (y[1] - z[1]) * s > a
            and (abs(x[1] - z[1]) <= max(1.5 * a, 0.25 * abs(y[1] - k1[1])))
        ):
            at = k1[1] + (k2[1] - k1[1]) * (y[0] - k1[0]) / (k2[0] - k1[0])
            if min((x[1] - k1[1]) * s, (z[1] - k2[1]) * s) >= a:
                return "head_shoulders", (y[1] - at) * s, neck
        tops = [x[1], y[1], z[1]]
        if (
            max(tops) - min(tops) <= max(0.8 * a, 0.2 * abs(y[1] - k1[1]))
            and abs(k1[1] - k2[1]) <= 1.5 * a
        ):
            low = k1 if (k1[1] - k2[1]) * s < 0 else k2
            flat = ((k1[0], low[1], -s), (k2[0], low[1], -s))
            return "triple", (sum(tops) / 3 - low[1]) * s, flat
    if len(q) >= 3:
        x, k1, y = q[-3:]
        if abs(x[1] - y[1]) <= max(0.6 * a, 0.2 * abs(x[1] - k1[1])) and y[0] - x[0] >= 8:
            return "double", ((x[1] + y[1]) / 2 - k1[1]) * s, ((x[0], k1[1], -s), (y[0], k1[1], -s))
    return None


KIND = {("double", 1): "double_top", ("double", -1): "double_bottom", ("triple", 1): "triple_top",
        ("triple", -1): "triple_bottom", ("head_shoulders", 1): "head_shoulders",
        ("head_shoulders", -1): "inverse_head_shoulders"}  # fmt: skip


def _at(line: tuple[Pivot, Pivot], i: int) -> float:
    (t0, p0, _), (t1, p1, _) = line
    return p0 + (p1 - p0) * (i - t0) / (t1 - t0) if t1 != t0 else p1


def _came_from(b: Sequence[Bar], first: int, span: int, s: int, level: float) -> bool:
    """Price was at or beyond `level` shortly before the pattern."""
    part = b[max(0, first - max(2 * span, 30)) : first]
    return bool(part) and (min(x.low for x in part) <= level if s > 0
                           else max(x.high for x in part) >= level)  # fmt: skip


def _wedge(p: list[Pivot], i: int, a: float) -> tuple[str, int, float, Any, Any] | None:
    """(kind, top or bottom, height, the line it breaks, the other line) of the last 4 pivots."""
    q = p[-4:]
    if len(q) < 4 or i - q[0][0] > MAX_BARS:
        return None
    hs, ls = [x for x in q if x[2] > 0], [x for x in q if x[2] < 0]
    if len(hs) != 2 or len(ls) != 2:
        return None
    up, lo = (hs[0], hs[1]), (ls[0], ls[1])
    w0, w1 = _at(up, q[0][0]) - _at(lo, q[0][0]), _at(up, i) - _at(lo, i)
    dh, dl = (hs[1][1] - hs[0][1]) / a, (ls[1][1] - ls[0][1]) / a
    if w0 < MIN_H * a or not 0 < w1 < 0.7 * w0:
        return None
    if dh >= 0.5 and dl >= 0.5:
        return "rising_wedge", 1, w0, lo, up
    if dh <= -0.5 and dl <= -0.5:
        return "falling_wedge", -1, w0, up, lo
    return None


def find(b: Sequence[Bar], forming: bool = True) -> list[dict[str, Any]]:
    """Every pattern in time order, as known at the close of its own candle; `forming`: also the
    one still waiting for its break at the last candle. Indexes are candles of `b`."""
    atr, used = _atr(b), set()
    piv: list[Pivot] = []
    out: list[dict[str, Any]] = []
    last = len(b) - 1
    way, ext = 1, (0, b[0].high, 1) if b else (0, 0.0, 1)  # the swing now, and its best price
    for i in range(1, len(b)):
        # a new extreme carries the swing on; SWING x ATR back from it makes it a turning point
        px = b[i].high if way > 0 else b[i].low
        back = b[i].low if way > 0 else b[i].high
        if (px - ext[1]) * way > 0:
            ext = (i, px, way)
        elif (ext[1] - back) * way >= SWING * atr[i] and i > ext[0]:
            piv.append(ext)
            way = -way
            ext = (i, back, way)
        pts_now = [*piv[-6:], ext]
        if i < WARMUP or len(piv) < 3:
            continue
        a, c, prev = atr[i], b[i].close, b[i - 1].close
        if not a > 0:
            continue
        for s in (1, -1):
            q = pts_now if ext[2] == s else pts_now[:-1]
            got = _shape(q, s, a) if q and q[-1][2] == s else None
            made: dict[str, Any] | None = None
            if got:
                kind, ht, neck = got
                pts = q[-3:] if kind == "double" else q[-5:]
                top = max(x[1] * s for x in pts) * s
                if (ht >= MIN_H * a and i - pts[0][0] <= MAX_BARS and _came_from(
                        b, pts[0][0], pts[-1][0] - pts[0][0], s, top - s * LEAD * ht)):  # fmt: skip
                    made = {"kind": KIND[kind, s], "points": pts, "neck": neck, "height": ht}
            if made is None and (wd := _wedge(q, i, a)) and wd[1] == s:
                kind, _, ht, line, other = wd
                pts = sorted((*line, *other))
                if _came_from(b, pts[0][0], pts[-1][0] - pts[0][0], s,
                              pts[0][1] - s * LEAD * ht):  # fmt: skip
                    made = {"kind": kind, "points": pts, "neck": line, "height": ht,
                            "other": other}  # fmt: skip
            if made is None:
                continue
            level, was = _at(made["neck"], i), _at(made["neck"], i - 1)
            end = made["points"][-1] if "other" not in made else made["other"][1]
            key = (made["kind"], made["points"][-1][0])
            stop = end[1] + s * BUFFER * a
            row = {**made, "side": "sell" if s > 0 else "buy", "level": level, "stop": stop,
                   "target": level - s * made["height"], "atr": a}  # fmt: skip
            if (c - level) * s < 0 <= (prev - was) * s:
                risk = (stop - c) * s
                if key in used or (c - row["target"]) * s <= 0:
                    continue
                if not RISK[0] * a <= risk <= RISK[1] * a:
                    continue
                used.add(key)
                out.append({**row, "status": "complete", "i": i, "entry": c})
            elif (forming and i == last and key not in used and (c - level) * s >= 0
                  and (end[1] - c) * s >= TURNED * a):  # fmt: skip
                out.append({**row, "status": "forming", "i": i, "entry": None})
    return out


def play(b: Sequence[Bar], i: int, side: str, entry: float, stop: float, target: float) -> tuple[
    str, int, float | None
]:  # fmt: skip
    """(target / stop / over / running, the candle, R after fees) after the break; the stop first
    when one candle touches both."""
    d = 1 if side == "buy" else -1
    r = (entry - stop) * d
    cost = FEE * entry / r
    for k in range(i + 1, min(i + 1 + HOLD, len(b))):
        if (b[k].low if d > 0 else b[k].high) * d <= stop * d:
            return "stop", k, -1 - cost
        if (b[k].high if d > 0 else b[k].low) * d >= target * d:
            return "target", k, (target - entry) * d / r - cost
    if i + HOLD < len(b):
        return "over", i + HOLD, (b[i + HOLD].close - entry) * d / r - cost
    return "running", len(b) - 1, None


@cache
def records() -> dict[str, Any]:
    return dict(json.loads(RECORD.read_text())) if RECORD.exists() else {}


def record(symbol: str, minutes: int, kind: str) -> dict[str, Any] | None:
    """How this pattern did on old prices: n, target %, R a trade, and R of random entries."""
    r = records().get(f"{symbol}:{minutes}:{kind}")
    return dict(r) if r else None


async def candles(pool: Any, symbol: str, minutes: int, n: int = CANDLES) -> list[Bar]:
    """The last `n` closed candles, from the coarsest stored timeframe that has them."""
    now = datetime.now(UTC)
    since = now - timedelta(minutes=minutes * (n + 1))
    best: list[Bar] = []
    for res, m in STORED.items():
        if minutes % m:
            continue
        if m == 1 and best and minutes >= 60:
            break  # years of 1m candles are not read for a slow chart
        rows = await pool.fetch(
            "SELECT extract(epoch FROM ts)::bigint AS t, open::float8 AS o, high::float8 AS h,"
            " low::float8 AS l, close::float8 AS c FROM candles WHERE symbol = $1"
            " AND resolution = $2 AND NOT is_mark AND ts >= $3 ORDER BY ts DESC LIMIT 150000",
            symbol, res, since,
        )  # fmt: skip
        got = resample([Bar(int(r["t"]), r["o"], r["h"], r["l"], r["c"]) for r in rows[::-1]],
                       minutes)  # fmt: skip
        if len(got) > len(best):
            best = got
        if len(best) >= n * 0.9:
            break
    done = int(now.timestamp()) - minutes * 60
    return [x for x in best if x.time <= done][-n:]


def _lead(b: Sequence[Bar], p: dict[str, Any]) -> list[tuple[int, float]]:
    """Where the move into the pattern started, for the first leg of the drawn shape."""
    if "other" in p:
        return []
    first, s = p["points"][0][0], 1 if p["side"] == "sell" else -1
    span = p["points"][-1][0] - first
    part = range(max(0, first - max(span // 2, 8)), first)
    if not part:
        return []
    i = min(part, key=lambda k: b[k].low if s > 0 else -b[k].high)
    return [(i, b[i].low if s > 0 else b[i].high)]


def rows(b: Sequence[Bar], symbol: str, minutes: int) -> list[dict[str, Any]]:
    """The patterns with times in place of candle numbers, their result and their record."""
    out = []
    for p in find(b):
        x: dict[str, Any] = {
            "kind": p["kind"], "name": NAMES[p["kind"]], "side": p["side"], "status": p["status"],
            "time": b[p["i"]].time, "entry": p["entry"], "level": round(p["level"], 2),
            "stop": round(p["stop"], 2), "target": round(p["target"], 2),
            "points": [{"t": b[i].time, "p": v} for i, v in
                       [*_lead(b, p), *((i, v) for i, v, _ in p["points"])]],
            "neck": [{"t": b[p["neck"][0][0]].time, "p": p["neck"][0][1]},
                     {"t": b[p["i"]].time, "p": round(p["level"], 2)}],
            "wedge": "other" in p, "end_time": None, "record": record(symbol, minutes, p["kind"]),
        }  # fmt: skip
        if p["entry"] is not None:
            how, k, _ = play(b, p["i"], p["side"], p["entry"], p["stop"], p["target"])
            x |= {"status": how, "end_time": None if how == "running" else b[k].time}
        out.append(x)
    return out


async def board(pool: Any, symbol: str, minutes: int) -> dict[str, Any]:
    """The patterns of one chart. Only a closed candle can change them, so an answer is kept until
    the next one closes (at most KEEP_MAX_S; KEEP_S while that candle is still being written)."""
    key, sec = (symbol, minutes), minutes * 60
    hit = _CACHE.get(key)
    if hit:
        age = time.monotonic() - hit[0]
        if age < KEEP_S or (age < KEEP_MAX_S and time.time() < hit[2]):
            return hit[1]
    b = await candles(pool, symbol, minutes)
    res = {"symbol": symbol, "minutes": minutes, "candles": len(b),
           "patterns": rows(b, symbol, minutes)}  # fmt: skip
    if len(_CACHE) >= 40:
        _CACHE.pop(min(_CACHE, key=lambda k: _CACHE[k][0]))
    # the last candle closed at time + sec; the next one closes sec after that
    _CACHE[key] = (time.monotonic(), res, float(b[-1].time + 2 * sec) if b else 0.0)
    return res


def past(r: dict[str, Any] | None) -> str:
    """The record in words."""
    if not r or r["n"] < 20:
        return "too few in the past to judge"
    return (f"in the past {r['n']} of these: {r['hit']}% reached the target, {r['r']:+.2f}R a trade"
            f" after fees (random entries {r['chance']:+.2f}R)")  # fmt: skip


SAYS = {"forming": "forming, not complete", "running": "complete, still running",
        "target": "reached its target", "stop": "failed (hit its stop)",
        "over": "ended without a result"}  # fmt: skip


def line(p: dict[str, Any]) -> str:
    way = "down" if p["side"] == "sell" else "up"
    out = (f"{p['name']} ({way}), {datetime.fromtimestamp(p['time'], UTC):%d %b %H:%M} UTC:"
           f" {SAYS[p['status']]}")  # fmt: skip
    if p["status"] == "forming":
        word = "below" if way == "down" else "above"
        out += f"; a close {word} {p['level']:,.1f} completes it"
    if p["status"] in ("forming", "running"):
        out += f", target {p['target']:,.1f}, wrong at {p['stop']:,.1f}"
    return f"{out}; {past(p['record'])}"


def text(d: dict[str, Any]) -> str:
    """For Jarvis."""
    m = d["minutes"]
    tf = f"{m // 1440}d" if m >= 1440 else f"{m // 60}h" if m >= 60 else f"{m}m"
    if not d["patterns"]:
        return f"{d['symbol']} {tf}: no major reversal pattern in the last {d['candles']} candles."
    return "\n".join([f"{d['symbol']} {tf}, newest first:",
                      *[f"- {line(p)}" for p in d["patterns"][-5:][::-1]]])  # fmt: skip
