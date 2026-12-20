"""Time Machine: the odds of a trade plan, from the symbol's own recent price moves.

Idea from day-trader-skill's trader-timemachine (MIT), rebuilt for 24/7 perpetuals. Before
risking money it asks: if the next hours play out like the last 60 days did at this time of
day, how often does this plan hit the target first, the stop first, or neither?

1. The pool: 60 days of 5-minute bars (from the 1-minute candles), each as four ratios to the
   bar before's close (open, high, low, close). Bars after a gap are left out.
2. One replay: start at the entry; for each 5 minutes ahead, pick a past bar from the same
   time of day (+-2 bars) at random and scale it to the current price. Stop first, then the
   target: a bar that touches both counts as the stop.
3. 10,000 replays (seed 19: the same plan gives the same numbers) give target first / stop
   first / neither (still open when the time is up) / green (target, or above the entry for a
   long at the end), the average R and the 5 / 50 / 95 % price at the end.
4. The history: the same plan run on every one of those past days from this time of day,
   on what really happened.
5. The verdict reads the average R (a trade still open at the end counts at the price then):
   under 0.05R either way "no real edge, close to a coin flip"; 0.05-0.15R "leans toward" the
   target / stop; more "strongly toward". (The skill's own test, target first vs break-even
   1 / (1 + R), is fair only with no time limit; in hours the nearer stop wins more often.)

It is a simulation from recent bars, not a prediction; fees and slippage are not in R.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

BAR_S = 300  # 5-minute bars
SLOTS = 86400 // BAR_S  # bars a day
WINDOW = 2  # +- bars of the same time of day
DAYS = 60
REPLAYS = 10_000
SEED = 19


@dataclass(frozen=True, slots=True)
class Bar:
    ts: int  # bar open, unix seconds
    o: float
    h: float
    low: float
    c: float


@dataclass(frozen=True, slots=True)
class Plan:
    long: bool
    entry: float
    stop: float
    target: float

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop)

    @property
    def rr(self) -> float:
        return abs(self.target - self.entry) / self.risk


def check_plan(p: Plan) -> str | None:
    """Why the plan cannot be simulated, or None."""
    if min(p.entry, p.stop, p.target) <= 0:
        return "prices must be above 0"
    if p.long and not p.stop < p.entry < p.target:
        return "a long needs stop < entry < target"
    if not p.long and not p.target < p.entry < p.stop:
        return "a short needs target < entry < stop"
    return None


def ratios(bars: list[Bar]) -> list[tuple[int, tuple[float, float, float, float]]]:
    """(slot of day, (o, h, l, c) / previous close) for each bar that follows its neighbour."""
    out = []
    for prev, b in pairwise(bars):
        if b.ts - prev.ts != BAR_S or prev.c <= 0:
            continue
        pc = prev.c
        out.append(((b.ts % 86400) // BAR_S, (b.o / pc, b.h / pc, b.low / pc, b.c / pc)))
    return out


def _walk(p: Plan, steps: Any) -> tuple[str, float]:
    """Walk one path of (h, l, c) multipliers from the entry: (outcome, price at the end)."""
    px = p.entry
    for h, lo, c in steps:
        hi_px, lo_px = px * h, px * lo
        if (lo_px <= p.stop) if p.long else (hi_px >= p.stop):
            return "stop", p.stop
        if (hi_px >= p.target) if p.long else (lo_px <= p.target):
            return "target", p.target
        px *= c
    return "neither", px


def _r(p: Plan, outcome: str, end: float) -> float:
    if outcome == "target":
        return p.rr
    if outcome == "stop":
        return -1.0
    return (end - p.entry) / p.risk * (1 if p.long else -1)


def verdict(avg_r: float) -> str:
    """One line from the average R (open trades counted at the price when the time is up).

    Not "target first vs break-even 1 / (1 + R)" (day-trader-skill's line): in a few hours the
    nearer stop is reached more often, so that test calls a plan with no edge a loser; the
    average R is fair over any time span."""
    if abs(avg_r) < 0.05:
        return "No real edge either way: close to a coin flip"
    side = "target" if avg_r > 0 else "stop"
    return f"{'Leans' if abs(avg_r) < 0.15 else 'Strongly'} toward the {side}"


def simulate(
    bars: list[Bar], p: Plan, *, start: datetime, hours: float = 8, replays: int = REPLAYS,
    seed: int = SEED,
) -> dict[str, Any]:  # fmt: skip
    """The odds of plan `p` starting at `start`, from `bars` (oldest first)."""
    steps = max(1, int(hours * 3600 // BAR_S))
    pool: dict[int, list[tuple[float, float, float]]] = {}
    for slot, (_o, h, lo, c) in ratios(bars):
        pool.setdefault(slot, []).append((h, lo, c))
    s0 = (int(start.timestamp()) % 86400) // BAR_S
    near: list[list[tuple[float, float, float]]] = []
    for k in range(steps):
        slot = (s0 + k) % SLOTS
        near.append(
            [x for d in range(-WINDOW, WINDOW + 1) for x in pool.get((slot + d) % SLOTS, [])]
        )
    if any(not n for n in near):
        return {"error": "not enough price history for this time of day"}
    rng = random.Random(seed)  # noqa: S311 - a simulation, not security
    counts = {"target": 0, "stop": 0, "neither": 0}
    green = 0
    rs: list[float] = []
    ends: list[float] = []
    for _ in range(replays):
        outcome, end = _walk(p, (rng.choice(n) for n in near))
        counts[outcome] += 1
        r = _r(p, outcome, end)
        green += outcome == "target" or (outcome == "neither" and r > 0)
        rs.append(r)
        ends.append(end)
    ends.sort()
    decided = counts["target"] + counts["stop"]
    hit = counts["target"] / decided * 100 if decided else None
    hist = history(bars, p, s0, steps)
    pct = {k: round(v / replays * 100, 1) for k, v in counts.items()}
    be = round(100 / (1 + p.rr), 1)
    out: dict[str, Any] = {
        "replays": replays,
        "hours": hours,
        "rr": round(p.rr, 2),
        "target_first": pct["target"],
        "stop_first": pct["stop"],
        "neither": pct["neither"],
        "green": round(green / replays * 100, 1),
        "avg_r": round(sum(rs) / len(rs), 2),
        "end_p5": ends[int(0.05 * replays)],
        "end_p50": ends[replays // 2],
        "end_p95": ends[int(0.95 * replays) - 1],
        "hit": round(hit, 1) if hit is not None else None,
        "breakeven": be,
        "history": hist,
        "days": DAYS,
    }
    out["verdict"] = verdict(out["avg_r"])
    out["text"] = summary(out)
    return out


def history(bars: list[Bar], p: Plan, s0: int, steps: int) -> dict[str, Any]:
    """The plan on each past day from the same time of day, on the real bars."""
    by_ts = {b.ts: b for b in bars}
    days = sorted({b.ts - b.ts % 86400 for b in bars})
    counts = {"target": 0, "stop": 0, "neither": 0}
    rs = []
    for day in days:
        t0 = day + s0 * BAR_S
        first = by_ts.get(t0 - BAR_S)
        if first is None or first.c <= 0:
            continue
        path = []
        for k in range(steps):
            b = by_ts.get(t0 + k * BAR_S)
            if b is None:
                break
            path.append((b.h / first.c, b.low / first.c, b.c / first.c))
        if len(path) < steps:
            continue  # the day had a gap (or is today): left out
        # the path relative to the start, as step-to-step multipliers
        steps_rel = []
        prev = 1.0
        for h, lo, c in path:
            steps_rel.append((h / prev, lo / prev, c / prev))
            prev = c
        outcome, end = _walk(p, steps_rel)
        counts[outcome] += 1
        rs.append(_r(p, outcome, end))
    n = sum(counts.values())
    return {"days": n, **counts, "avg_r": round(sum(rs) / n, 2) if n else None}


def summary(o: dict[str, Any]) -> str:
    h = o["history"]
    hist = (
        f" On the last {h['days']} real days from this time: target {h['target']}, stop"
        f" {h['stop']}, neither {h['neither']} (avg {h['avg_r']:+.2f}R)."
        if h["days"]
        else ""
    )
    return (
        f"{o['verdict']} (average {o['avg_r']:+.2f}R before fees, {o['rr']:.2f}R target):"
        f" target first {o['target_first']:.0f}%, stop first {o['stop_first']:.0f}%, still"
        f" open {o['neither']:.0f}% after {o['hours']:g} h.{hist} A simulation from the last"
        f" {o['days']} days of this symbol, not a prediction; small leans can be noise."
    )


async def load_bars(pool: Any, symbol: str, now: datetime, days: int = DAYS) -> list[Bar]:
    rows = await pool.fetch(
        "SELECT date_bin(interval '5 minutes', ts, TIMESTAMPTZ '2000-01-01 00:00Z') AS b,"
        " (array_agg(open ORDER BY ts))[1] AS o, max(high) AS h, min(low) AS l,"
        " (array_agg(close ORDER BY ts DESC))[1] AS c FROM candles"
        " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark AND ts >= $2 AND ts < $3"
        " GROUP BY b ORDER BY b",
        symbol, now - timedelta(days=days), now,
    )  # fmt: skip
    return [Bar(int(r["b"].timestamp()), float(r["o"]), float(r["h"]), float(r["l"]),
                float(r["c"])) for r in rows]  # fmt: skip


async def odds(
    pool: Any, symbol: str, *, long: bool, entry: float, stop: float, target: float,
    hours: float = 8, now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The Time Machine for one plan (runs the replays off the event loop)."""
    p = Plan(long, entry, stop, target)
    bad = check_plan(p)
    if bad:
        return {"error": bad}
    now = now or datetime.now(UTC)
    bars = await load_bars(pool, symbol, now)
    if len(bars) < SLOTS * 5:
        return {"error": f"not enough {symbol} price history yet (need 5+ days of candles)"}
    out = await asyncio.to_thread(simulate, bars, p, start=now, hours=hours)
    return {"symbol": symbol, "side": "long" if long else "short", "entry": entry,
            "stop": stop, "target": target, **out}  # fmt: skip


async def odds_both(
    pool: Any, symbol: str, *, entry: float, stop_dist: float, target_dist: float,
    hours: float = 8, now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The same stop and target distances as a long and as a short from `entry`, on one load
    of the bars: the chart's order card shows both before you pick a side."""
    if entry <= 0 or stop_dist <= 0 or target_dist <= 0 or stop_dist >= entry:
        return {"error": "entry, stop distance and target distance must be positive"}
    now = now or datetime.now(UTC)
    bars = await load_bars(pool, symbol, now)
    if len(bars) < SLOTS * 5:
        return {"error": f"not enough {symbol} price history yet (need 5+ days of candles)"}
    long = Plan(True, entry, entry - stop_dist, entry + target_dist)
    short = Plan(False, entry, entry + stop_dist, entry - target_dist)
    lo, sh = await asyncio.gather(
        asyncio.to_thread(simulate, bars, long, start=now, hours=hours),
        asyncio.to_thread(simulate, bars, short, start=now, hours=hours),
    )
    return {"symbol": symbol, "entry": entry, "stop_dist": stop_dist,
            "target_dist": target_dist, "hours": hours, "long": lo, "short": sh}  # fmt: skip
