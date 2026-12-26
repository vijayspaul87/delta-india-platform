"""The worst-drop check: is a paper bot broken, or only unlucky?

A bot's trades in the old test (expected.json: R per trade, bitcoin June 2020 to November 2023,
made by engine/scripts/old_years.py) are drawn again at random, thousands of times. That shows how
deep a drop is normal for a bot that still works. A paper record worse than 95 % of those runs is
not normal bad luck. It cannot see a lost edge that a few trades do not show yet, and it ignores
that losses can come in clusters, so real drops can be deeper. No AI, read-only."""

from __future__ import annotations

import random
from functools import cache
from pathlib import Path
from typing import Any

from engine.common import jsonx

FILE = Path(__file__).with_name("expected.json")
RUNS = 2000
AHEAD = 50  # trades looked ahead
MIN_TRADES = 10  # fewer paper trades say nothing


@cache
def expected() -> dict[str, list[float]]:
    d: dict[str, list[float]] = jsonx.loads(FILE.read_bytes())
    return d


def worst(rs: list[float]) -> float:
    """The deepest fall from a high of the running total, in R."""
    total = high = deep = 0.0
    for r in rs:
        total += r
        high = max(high, total)
        deep = max(deep, high - total)
    return deep


@cache
def runs(name: str, n: int) -> tuple[list[float], list[float]]:
    """(worst drops, totals) of RUNS random runs of `n` trades, each sorted."""
    rs, rnd = expected()[name], random.Random(n)  # noqa: S311 (a simulation)
    drops, totals = [], []
    for _ in range(RUNS):
        pick = rnd.choices(rs, k=n)
        drops.append(worst(pick))
        totals.append(sum(pick))
    return sorted(drops), sorted(totals)


def check(name: str, rs: list[float]) -> dict[str, Any] | None:
    """`rs`: the bot's closed paper trades in R, oldest first. None for a bot without a test."""
    if name not in expected():
        return None
    drops, totals = runs(name, AHEAD)
    out: dict[str, Any] = {
        "ahead": AHEAD,
        "usual_drop": round(drops[RUNS // 2], 1),
        "bad_drop": round(drops[int(RUNS * 0.95)], 1),
        "red_pct": round(100 * sum(t < 0 for t in totals) / RUNS),
        "trades": len(rs), "drop": round(worst(rs), 1), "verdict": "early",
    }  # fmt: skip
    if len(rs) >= MIN_TRADES:
        d, t = runs(name, len(rs))
        bad = worst(rs) > d[int(RUNS * 0.95)] or sum(rs) < t[int(RUNS * 0.05)]
        out["verdict"] = "broken" if bad else "normal"
    return out


SAYS = {"early": "too few paper trades to check", "normal": "its paper results are normal for it",
        "broken": "WORSE than bad luck explains: pause it"}  # fmt: skip


def line(c: dict[str, Any]) -> str:
    return (
        f"worst-drop check: {SAYS[c['verdict']]}; worst drop so far {c['drop']}R. If it works as"
        f" tested, {c['ahead']} trades usually bring a drop of {c['usual_drop']}R, 1 run in 20"
        f" more than {c['bad_drop']}R, and {c['red_pct']}% of runs still end in a loss"
    )
