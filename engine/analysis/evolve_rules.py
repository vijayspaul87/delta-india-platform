"""The self-improvement engine's fixed rules (engine/analysis/evolve.py runs them): what it may try,
how a trial is judged, and what it learns about its own trials. Pure functions, no database, no AI.

Nothing the engine does can change this file, so it cannot loosen its own test. The owner's plan,
in code:
- cut losses: every version has a stop, set at the entry; it only ever moves toward profit
- drag the profits: every version trails; there is no fixed target to try
- not greedy: only exits are tried. Never the size, the risk, the side, or a trade more
- stick to the plan: one small step on one setting at a time; open trades keep their exits
- react to the market: leaving when the 4h trend turns is one of the settings
"""

from __future__ import annotations

import math
from typing import Any

Exits = dict[str, float]

# setting -> its allowed values, in steps. stop and trail multiply the bot's own distances; start
# and be are in R; flip 1 = leave when the 4h trend turns against the trade.
STEPS: dict[str, tuple[float, ...]] = {
    "trail": (0.5, 0.75, 1.0, 1.5, 2.0),
    "start": (0.5, 1.0, 1.5, 2.0),
    "be": (0.0, 1.0, 1.5),
    "flip": (0.0, 1.0),
    "stop": (0.75, 1.0, 1.5),
}
BASE: Exits = {"trail": 1.0, "start": 1.0, "be": 0.0, "flip": 0.0, "stop": 1.0}

FIRST, LAST = 20, 40  # new trades before the first look, and the most a trial gets
SURE_T = 1.64  # about 95 % sure the new version is better, trade by trade
MIN_GAIN = 0.05  # R per trade: a smaller gain is not worth a change
WATCH = 20  # new trades after a change in which it must not do worse than what it replaced
SHRINK = 20  # past trades count as if this many showed no difference
HABIT = 0.1  # how much (R) the record of a kind of change moves its place in the queue


def valid(x: Exits) -> bool:
    """Inside the fence: known settings at allowed values, nothing else."""
    return set(x) == set(STEPS) and all(v in STEPS[k] for k, v in x.items())


def moves(now: Exits) -> list[tuple[str, Exits]]:
    """Every version one step away: (kind of change like "trail+", the exits)."""
    out = []
    for k, vals in STEPS.items():
        i = vals.index(now[k])
        for j, sign in ((i + 1, "+"), (i - 1, "-")):
            if 0 <= j < len(vals):
                out.append((k + sign, {**now, k: vals[j]}))
    return out


def summary(diffs: list[float]) -> dict[str, Any]:
    """New minus old, trade by trade: how many, the average and its t."""
    n = len(diffs)
    if not n:
        return {"n": 0, "gain": 0.0, "t": 0.0}
    m = sum(diffs) / n
    sd = math.sqrt(sum((d - m) ** 2 for d in diffs) / (n - 1)) if n > 1 else 0.0
    return {"n": n, "gain": round(m, 3), "t": round(m / sd * math.sqrt(n), 2) if sd else 0.0}


def judge(diffs: list[float]) -> str:
    """testing / keep / drop, looking only twice (after FIRST and LAST new trades): looking every
    day would let luck pass sooner or later."""
    if len(diffs) < FIRST:
        return "testing"
    s = summary(diffs[:FIRST])
    if s["gain"] >= MIN_GAIN and s["t"] >= SURE_T:
        return "keep"
    if s["gain"] <= 0:
        return "drop"
    if len(diffs) < LAST:
        return "testing"
    s = summary(diffs[:LAST])
    return "keep" if s["gain"] >= MIN_GAIN and s["t"] >= SURE_T else "drop"


def judge_watch(diffs: list[float]) -> str:
    """watching / good / back: a kept change that does worse than the old version on its next
    WATCH trades goes back."""
    if len(diffs) < WATCH:
        return "watching"
    return "good" if summary(diffs[:WATCH])["gain"] >= 0 else "back"


def habit(kind: str, record: dict[str, tuple[int, int]]) -> float:
    """What earlier trials taught about this kind of change: -0.5 (never helped) to +0.5."""
    kept, tried = record.get(kind, (0, 0))
    return (kept + 1) / (tried + 2) - 0.5


def pick(options: list[tuple[str, Exits, list[float]]],
         record: dict[str, tuple[int, int]]) -> tuple[str, Exits] | None:  # fmt: skip
    """The change to try next: its gain on past trades (shrunk: past trades only choose, new ones
    decide) and what earlier trials of its kind taught. None when nothing looks better."""
    best, top = None, 0.0
    for i, (kind, exits, past) in enumerate(options):
        gain = sum(past) / (len(past) + SHRINK)
        # with no past at all the order of STEPS decides: letting winners run comes first
        score = gain + HABIT * habit(kind, record) + (1e-3 / (i + 1) if not past else 0)
        if score > top:
            best, top = (kind, exits), score
    return best
