"""A small rule language for strategies, so that an idea is data, not code.

Claude (engine/analysis/ideadesk.py) writes an idea as a dict in this language; this module checks
it, finds its signals and trades it on past candles. Nothing here can place an order or run text
from outside: a condition is one of WORDS with bounded numbers, everything else is refused.

Every condition is written for the BUY side and mirrored for a SELL ("breakout" = close above the
highest high of the last n bars for a buy, below the lowest low for a sell). All of an idea's
conditions must be true at the close of a candle; the trade enters there. Only closed candles are
read, the higher timeframes too.

Exits: a stop of stop_atr x ATR(14) of the idea's candles; a target of target_r (0 = none), the stop
to the entry at be_r (0 = never), a stop trailing trail_atr x that ATR behind the best price once
trail_after_r is reached (0 = none). The same exits as a strategy paper trade
(engine/agents/setups/bot.py paper_exit_trail), so the test and the paper record can be compared.
"""

from __future__ import annotations

import bisect
import itertools
import json
import math
from collections.abc import Callable, Sequence
from typing import Any

from engine.strategies.ta import Bar, atr, ema, isna, resample, rma, sma

TIMEFRAMES = (15, 30, 60, 240)
SYMBOLS = ("BTCUSD", "XAUTUSD")
SIDES = ("buy", "sell", "both")
MAX_CONDITIONS = 4
STEP_MIN = 5  # exits are replayed on 5-minute candles; the stop wins a candle touching both

# word -> (what it means for a BUY, {number: (lowest, highest)})
WORDS: dict[str, tuple[str, dict[str, tuple[float, float]]]] = {
    "trend_4h": ("the 4h EMA 50 is above the 4h EMA 200", {}),
    "against_4h": ("the 4h EMA 50 is below the 4h EMA 200", {}),
    "trend_1d": ("the last closed day is above its 20-day average", {}),
    "above_ema": ("close above the EMA n", {"n": (5, 200)}),
    "touch_ema": ("the low touched the EMA n and the close is above it", {"n": (5, 200)}),
    "stretched": ("close at least x ATR below the EMA n", {"n": (10, 200), "x": (0.5, 8)}),
    "breakout": ("close above the highest high of the n bars before", {"n": (5, 200)}),
    "false_break": ("low under the lowest low of the n bars before, close back above it",
                    {"n": (5, 200)}),
    "rsi_below": ("RSI n below x (a dip)", {"n": (2, 30), "x": (3, 50)}),
    "rsi_above": ("RSI n above x (strength)", {"n": (2, 30), "x": (50, 97)}),
    "squeeze": ("quiet: ATR 14 under x times ATR 100", {"x": (0.3, 1.0)}),
    "expansion": ("loud: ATR 14 over x times ATR 100", {"x": (1.0, 3.0)}),
    "strong_candle": ("range of at least x ATR, closing in its top quarter", {"x": (0.8, 5)}),
    "moved": ("price up at least x ATR over the last n bars", {"n": (1, 100), "x": (0.5, 15)}),
    "dropped": ("price down at least x ATR over the last n bars", {"n": (1, 100), "x": (0.5, 15)}),
    "day_break": ("first close above yesterday's high (UTC)", {}),
    "day_sweep": ("low under yesterday's low, close back above it", {}),
    "volume": ("volume at least x times its 20-bar average", {"x": (1, 6)}),
    # flow (Chart.flow): hourly samples, always at least FLOW_LAG_S old, so a test and the live
    # reading see the same number
    "funding_low": ("funding of the last 24h in the lowest x % of its last 30 days (longs are not"
                    " crowded)", {"x": (2, 45)}),
    "funding_high": ("funding of the last 24h above x % of its last 30 days (longs pay up)",
                     {"x": (55, 98)}),
    "oi_up": ("open interest up at least x % over the last n bars (new money; the same for both"
              " sides)", {"n": (1, 100), "x": (0.5, 40)}),
    "oi_down": ("open interest down at least x % over the last n bars (positions closed; the same"
                " for both sides)", {"n": (1, 100), "x": (0.5, 40)}),
}  # fmt: skip
FLOW = {"funding_low": "FUNDING", "funding_high": "FUNDING", "oi_up": "OI", "oi_down": "OI"}
FLOW_LAG_S = 600
FLOW_STALE_S = 3 * 3600  # a sample older than this counts as missing
FUNDING_DAYS = 30
# Delta settles funding this often (rate_exchange_interval, /v2/products); rates are % per interval
FUNDING_EVERY_S = {"BTCUSD": 8 * 3600, "XAUTUSD": 4 * 3600}
FUNDING_GUESS = 0.02  # % per 8h a BUY pays where no rate is stored (the usual 0.01, doubled)
EXITS: dict[str, tuple[float, float]] = {
    "stop_atr": (0.8, 6), "target_r": (0, 10), "be_r": (0, 5), "trail_atr": (0, 15),
    "trail_after_r": (0, 5),
}  # fmt: skip


class BadRule(ValueError):
    pass


def _num(name: str, v: Any, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
        raise BadRule(f"{name} must be a number")
    if not lo <= v <= hi:
        raise BadRule(f"{name} must be {lo:g} to {hi:g}")
    return float(v)


def check(spec: dict[str, Any]) -> dict[str, Any]:
    """The idea in its one clean form (only known keys, whole numbers whole). Raises BadRule."""
    tf, side, sym = spec.get("tf"), spec.get("side"), spec.get("symbol")
    if tf not in TIMEFRAMES:
        raise BadRule(f"tf: one of {TIMEFRAMES}")
    if side not in SIDES:
        raise BadRule(f"side: one of {SIDES}")
    if sym not in SYMBOLS:
        raise BadRule(f"symbol: one of {SYMBOLS}")
    when = spec.get("when")
    if not isinstance(when, list) or not 1 <= len(when) <= MAX_CONDITIONS:
        raise BadRule(f"when: 1 to {MAX_CONDITIONS} conditions")
    out = []
    for c in when:
        word = c.get("is") if isinstance(c, dict) else None
        if word not in WORDS:
            raise BadRule(f"unknown condition {str(word)[:40]!r}")
        row: dict[str, Any] = {"is": word}
        for k, (lo, hi) in WORDS[word][1].items():
            v = _num(f"{word}.{k}", c.get(k), lo, hi)
            row[k] = int(v) if k == "n" else v
        out.append(row)
    if len({json.dumps(c, sort_keys=True) for c in out}) != len(out):
        raise BadRule("the same condition twice")
    hours = sorted({int(h) for h in spec.get("hours_utc") or [] if isinstance(h, int)})
    if any(not 0 <= h <= 23 for h in hours):
        raise BadRule("hours_utc: 0 to 23")
    ex = {k: _num(k, spec.get(k, 0), lo, hi) for k, (lo, hi) in EXITS.items()}
    if ex["target_r"] == 0 and ex["trail_atr"] == 0:
        raise BadRule("needs a target_r or a trail_atr")
    if 0 < ex["target_r"] < 1:
        raise BadRule("target_r must be 0 or at least 1")
    return {"symbol": sym, "tf": tf, "side": side, "when": sorted(out, key=lambda c: str(c["is"])),
            "hours_utc": hours if len(hours) < 24 else [], **ex}  # fmt: skip


def same(a: dict[str, Any]) -> str:
    """One text per idea: two ideas with the same rules are the same idea."""
    return json.dumps(a, sort_keys=True)


def words(spec: dict[str, Any]) -> str:
    """The idea in plain words, for the owner."""
    tf = {15: "15m", 30: "30m", 60: "1h", 240: "4h"}[spec["tf"]]
    conds = []
    for c in spec["when"]:
        text = WORDS[c["is"]][0]
        for k in ("n", "x"):
            if k in c:
                text = _put(text, k, f"{c[k]:g}")
        conds.append(text)
    who = {"buy": "BUY", "sell": "SELL (every rule mirrored)", "both": "BUY (mirrored for a SELL)"}
    s = f"{who[spec['side']]} on {tf} candles when " + "; ".join(conds)
    if spec["hours_utc"]:
        s += "; only at " + ", ".join(str(h) for h in spec["hours_utc"]) + "h UTC"
    s += f". Stop {spec['stop_atr']:g} ATR"
    s += f", target {spec['target_r']:g}R" if spec["target_r"] else ", no fixed target"
    if spec["be_r"]:
        s += f", stop to entry at +{spec['be_r']:g}R"
    if spec["trail_atr"]:
        s += f", trailing {spec['trail_atr']:g} ATR from +{spec['trail_after_r']:g}R"
    return s + "."


def _put(text: str, k: str, v: str) -> str:
    return " ".join(v if w == k else w for w in text.split(" "))


def rsi(src: Sequence[float], n: int) -> list[float]:
    up = [math.nan] + [max(b - a, 0.0) for a, b in itertools.pairwise(src)]
    dn = [math.nan] + [max(a - b, 0.0) for a, b in itertools.pairwise(src)]
    return [
        math.nan if isna(u) or isna(d) else 100.0 if d == 0 else 100 - 100 / (1 + u / d)
        for u, d in zip(rma(up, n), rma(dn, n), strict=True)
    ]


class Chart:
    """The candles of one symbol with the indicators asked for, each worked out once."""

    def __init__(
        self, bars5: Sequence[Bar], flow: dict[str, list[tuple[int, float]]] | None = None
    ) -> None:
        """`flow`: "FUNDING" and "OI" as (whole hour it was read at, value), oldest first."""
        self.b5 = list(bars5)
        self.flow = flow or {}
        self.t5 = [b.time for b in self.b5]
        self._bars: dict[int, list[Bar]] = {}
        self._memo: dict[tuple[Any, ...], Any] = {}

    def bars(self, tf: int) -> list[Bar]:
        if tf not in self._bars:
            self._bars[tf] = resample(self.b5, tf)
        return self._bars[tf]

    def get(self, key: tuple[Any, ...], make: Callable[[], Any]) -> Any:
        if key not in self._memo:
            self._memo[key] = make()
        return self._memo[key]

    def closes(self, tf: int) -> list[float]:
        return self.get(("c", tf), lambda: [b.close for b in self.bars(tf)])  # type: ignore[no-any-return]

    def ema(self, tf: int, n: int) -> list[float]:
        return self.get(("ema", tf, n), lambda: ema(self.closes(tf), n))  # type: ignore[no-any-return]

    def atr(self, tf: int, n: int = 14) -> list[float]:
        return self.get(("atr", tf, n), lambda: atr(self.bars(tf), n))  # type: ignore[no-any-return]

    def rsi(self, tf: int, n: int) -> list[float]:
        return self.get(("rsi", tf, n), lambda: rsi(self.closes(tf), n))  # type: ignore[no-any-return]

    def extreme(self, tf: int, n: int, high: bool) -> list[float]:
        """Highest high (lowest low) of the n bars BEFORE each bar."""

        def make() -> list[float]:
            v = [b.high if high else -b.low for b in self.bars(tf)]
            out = [math.nan] * len(v)
            q: list[int] = []  # a falling queue of bar numbers
            head = 0
            for i in range(len(v)):
                if i >= n:
                    while q[head] < i - n:
                        head += 1
                    out[i] = v[q[head]] if high else -v[q[head]]
                while len(q) > head and v[q[-1]] <= v[i]:
                    q.pop()
                q.append(i)
            return out

        return self.get(("ext", tf, n, high), make)  # type: ignore[no-any-return]

    def higher(self, tf: int, high_tf: int, name: str) -> list[int]:
        """Per bar of tf: the trend (+1 / -1 / 0) of the last higher bar CLOSED by its close."""

        def make() -> list[int]:
            hb = self.bars(high_tf)
            if name == "ema":
                f, s = self.ema(high_tf, 50), self.ema(high_tf, 200)
            else:
                f, s = self.closes(high_tf), sma(self.closes(high_tf), 20)
            sign = [0 if isna(a) or isna(b) else (a > b) - (a < b)
                    for a, b in zip(f, s, strict=True)]  # fmt: skip
            ends = [b.time + high_tf * 60 for b in hb]
            out = []
            for b in self.bars(tf):
                j = bisect.bisect_right(ends, b.time + tf * 60) - 1
                out.append(sign[j] if j >= 0 else 0)
            return out

        return self.get(("hi", tf, high_tf, name), make)  # type: ignore[no-any-return]

    def yesterday(self, tf: int) -> list[tuple[float, float]]:
        """(high, low) of the UTC day before each bar's day."""

        def make() -> list[tuple[float, float]]:
            days = {b.time: (b.high, b.low) for b in self.bars(1440)}
            return [
                days.get(b.time // 86400 * 86400 - 86400, (math.nan, math.nan))
                for b in self.bars(tf)
            ]

        return self.get(("yday", tf), make)  # type: ignore[no-any-return]

    def _samples(self, name: str, tf: int) -> list[int]:
        """Per bar of tf: the number of the newest usable sample at its close, or -1."""

        def make() -> list[int]:
            ts = [t for t, _ in self.flow.get(name, [])]
            out = []
            for b in self.bars(tf):
                t = b.time + tf * 60 - FLOW_LAG_S
                j = bisect.bisect_right(ts, t) - 1
                out.append(j if j >= 0 and t - ts[j] <= FLOW_STALE_S else -1)
            return out

        return self.get(("smp", name, tf), make)  # type: ignore[no-any-return]

    def funding_rank(self, tf: int) -> list[float]:
        """0 to 100: where the 24h average funding stands in its last 30 days. Equal values count
        half, so funding stuck at one rate reads 50 (neither side is crowded)."""

        def rank() -> list[float]:
            s = self.flow.get("FUNDING", [])
            avg: list[float] = []
            out: list[float] = []
            win: list[float] = []  # win: the last 30 days, sorted
            total, a = 0.0, 0
            for i, (t, v) in enumerate(s):
                total += v
                while s[a][0] <= t - 86400:
                    total -= s[a][1]
                    a += 1
                avg.append(round(total / (i - a + 1), 6))
            j = 0
            for i, (t, _) in enumerate(s):
                bisect.insort(win, avg[i])
                while s[j][0] <= t - FUNDING_DAYS * 86400:
                    win.pop(bisect.bisect_left(win, avg[j]))
                    j += 1
                lo, hi = bisect.bisect_left(win, avg[i]), bisect.bisect_right(win, avg[i])
                full = len(win) >= FUNDING_DAYS * 24 * 0.8
                out.append(50.0 * (lo + hi) / len(win) if full else math.nan)
            return out

        r = self.get(("frank",), rank)
        return self.get(  # type: ignore[no-any-return]
            ("frank", tf),
            lambda: [r[j] if j >= 0 else math.nan for j in self._samples("FUNDING", tf)],
        )

    def oi(self, tf: int) -> list[float]:
        s = self.flow.get("OI", [])
        return self.get(  # type: ignore[no-any-return]
            ("oi", tf), lambda: [s[j][1] if j >= 0 else math.nan for j in self._samples("OI", tf)]
        )

    def volume(self, tf: int) -> list[float]:
        return self.get(("vol", tf), lambda: sma([b.volume for b in self.bars(tf)], 20))  # type: ignore[no-any-return]


def _true(ch: Chart, tf: int, c: dict[str, Any], i: int, d: int) -> bool:
    """One condition at bar i for side d. A missing value (nan) makes every comparison false."""
    w, b = c["is"], ch.bars(tf)[i]
    n, x = int(c.get("n", 0)), float(c.get("x", 0))
    near, far = (b.low, b.high) if d == 1 else (b.high, b.low)  # the side a buy dips to
    if w in ("trend_4h", "against_4h"):
        return ch.higher(tf, 240, "ema")[i] == (d if w == "trend_4h" else -d)
    if w == "trend_1d":
        return ch.higher(tf, 1440, "sma")[i] == d
    if w == "rsi_below":
        r = ch.rsi(tf, n)[i]
        return (r if d == 1 else 100 - r) < x
    if w == "rsi_above":
        r = ch.rsi(tf, n)[i]
        return (r if d == 1 else 100 - r) > x
    if w in ("funding_low", "funding_high"):
        f = ch.funding_rank(tf)[i]
        f = f if d == 1 else 100 - f
        return f <= x if w == "funding_low" else f >= x
    if w in ("oi_up", "oi_down"):
        was = ch.oi(tf)[i - n] if i >= n else math.nan
        if isna(was) or was <= 0:
            return False
        pct = (ch.oi(tf)[i] / was - 1) * 100
        return pct >= x if w == "oi_up" else pct <= -x
    if w == "volume":
        v = ch.volume(tf)[i]
        return v > 0 and b.volume >= x * v
    if w in ("day_break", "day_sweep"):
        hi, lo = ch.yesterday(tf)[i]
        if w == "day_sweep":
            lvl = lo if d == 1 else hi
            return (near - lvl) * d < 0 < (b.close - lvl) * d
        lvl = hi if d == 1 else lo
        p = ch.bars(tf)[i - 1] if i else b
        return (b.close - lvl) * d > 0 >= (p.close - lvl) * d
    if w in ("breakout", "false_break"):
        if w == "breakout":
            return (b.close - ch.extreme(tf, n, d == 1)[i]) * d > 0
        lvl = ch.extreme(tf, n, d == -1)[i]
        return (near - lvl) * d < 0 < (b.close - lvl) * d
    if w in ("above_ema", "touch_ema"):
        e = ch.ema(tf, n)[i]
        return (b.close - e) * d > 0 and (w == "above_ema" or (near - e) * d <= 0)
    a = ch.atr(tf)[i]
    if isna(a) or a <= 0:
        return False
    if w == "stretched":
        return (ch.ema(tf, n)[i] - b.close) * d >= x * a
    if w == "squeeze":
        return a < x * ch.atr(tf, 100)[i]
    if w == "expansion":
        return a > x * ch.atr(tf, 100)[i]
    if w == "strong_candle":
        rng = b.high - b.low
        return rng >= x * a and abs(far - b.close) <= 0.25 * rng
    if i < n:
        return False
    gone = (b.close - ch.bars(tf)[i - n].close) * d
    return gone >= x * a if w == "moved" else -gone >= x * a


def signal_at(ch: Chart, spec: dict[str, Any], i: int) -> dict[str, Any] | None:
    """The idea's trade at the close of bar i, or None."""
    tf = spec["tf"]
    b, a = ch.bars(tf)[i], ch.atr(tf)[i]
    close_t = b.time + tf * 60
    if isna(a) or a <= 0:
        return None
    if spec["hours_utc"] and close_t // 3600 % 24 not in spec["hours_utc"]:
        return None
    for d in {"buy": (1,), "sell": (-1,), "both": (1, -1)}[spec["side"]]:
        if all(_true(ch, tf, c, i, d) for c in spec["when"]):
            risk = spec["stop_atr"] * a
            return {"side": "buy" if d == 1 else "sell", "entry": b.close,
                    "stop": b.close - d * risk, "atr": a, "time": b.time,
                    "close_time": close_t}  # fmt: skip
    return None


def funding_paid(rates: list[tuple[int, float]], sym: str, d: int, start: int, end: int) -> float:
    """Funding a position paid from `start` to `end`, as a share of its value (minus: received)."""
    every, total = FUNDING_EVERY_S[sym], 0.0
    for t in range((start // every + 1) * every, end + 1, every):
        j = bisect.bisect_right(rates, (t, math.inf)) - 1
        if j >= 0 and t - rates[j][0] <= FLOW_STALE_S:
            total += rates[j][1] * d
        elif d == 1:
            total += FUNDING_GUESS * every / (8 * 3600)
    return total / 100


def trades(ch: Chart, spec: dict[str, Any], start: int, end: int, maker: float, taker: float,
           slip: float = 0.0002, gst: float = 0.18) -> list[dict[str, Any]]:  # fmt: skip
    """The idea traded from `start` to `end` (epoch seconds), one trade at a time: R after fees,
    GST, slippage and funding. A trade still open at the end is not counted."""
    tf = spec["tf"]
    bars = ch.bars(tf)
    out: list[dict[str, Any]] = []
    free = start
    i = bisect.bisect_left([b.time for b in bars], start)
    for j in range(i, len(bars)):
        if bars[j].time + tf * 60 < free or bars[j].time + tf * 60 >= end:
            continue
        s = signal_at(ch, spec, j)
        if s is None:
            continue
        d = 1 if s["side"] == "buy" else -1
        entry = s["entry"] * (1 + d * slip)
        risk = abs(entry - s["stop"])
        hit = _exit(ch, spec, s, entry, d, risk, end)
        if hit is None:
            break
        px, why, t = hit
        if why != "tp":
            px *= 1 - d * slip
        fees = (entry * taker + px * (maker if why == "tp" else taker)) * (1 + gst)
        fees += entry * funding_paid(
            ch.flow.get("FUNDING", []), spec["symbol"], d, s["close_time"], t
        )
        out.append({"time": s["close_time"], "side": s["side"], "exit": t, "why": why,
                    "r": round(((px - entry) * d - fees) / risk, 4)})  # fmt: skip
        free = t
    return out


def _exit(ch: Chart, spec: dict[str, Any], s: dict[str, Any], entry: float, d: int,
          risk: float, end: int) -> tuple[float, str, int] | None:  # fmt: skip
    stop0 = stop = s["stop"]
    tp = entry + d * spec["target_r"] * risk if spec["target_r"] else None
    best = entry
    trail, after, be = spec["trail_atr"] * s["atr"], spec["trail_after_r"], spec["be_r"]
    for k in range(bisect.bisect_left(ch.t5, s["close_time"]), len(ch.b5)):
        b = ch.b5[k]
        if b.time >= end:
            return None
        lo, hi = (b.low, b.high) if d == 1 else (b.high, b.low)
        t = b.time + STEP_MIN * 60
        if (lo - stop) * d <= 0:
            px = b.open if (b.open - stop) * d < 0 else stop  # a gap past the stop fills worse
            return px, "sl" if stop == stop0 else "trail", t
        if tp is not None and (hi - tp) * d >= 0:
            return tp, "tp", t
        if (hi - best) * d > 0:
            best = hi
        gain = (best - entry) * d
        if be and gain >= be * risk and (entry - stop) * d > 0:
            stop = entry
        if trail and gain >= after * risk and (best - d * trail - stop) * d > 0:
            stop = best - d * trail
    return None
