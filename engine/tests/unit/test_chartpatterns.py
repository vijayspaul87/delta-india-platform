"""Reversal patterns: found at the close that completes them, from closed candles only."""

import itertools

import pytest

from engine.analysis import chartpatterns as P
from engine.strategies.ta import Bar


def path(points, n=10, wiggle=0.5):
    """1h candles that walk through the points, n a leg."""
    px = [points[0]] * 60
    for a, z in itertools.pairwise(points):
        px += [a + (z - a) * k / n for k in range(1, n + 1)]
    return [Bar(1_800_000_000 + i * 3600, px[max(i - 1, 0)], max(p, px[max(i - 1, 0)]) + wiggle,
                min(p, px[max(i - 1, 0)]) - wiggle, p) for i, p in enumerate(px)]  # fmt: skip


TOPS = {
    "double_top": [100, 130, 115, 130, 108],
    "triple_top": [100, 130, 115, 130, 115, 130, 108],
    "head_shoulders": [100, 125, 113, 137, 113, 125, 106],
    "rising_wedge": [55, 110, 95, 118, 107, 122, 108],
}
MIRROR = {"double_top": "double_bottom", "triple_top": "triple_bottom",
          "head_shoulders": "inverse_head_shoulders", "rising_wedge": "falling_wedge"}  # fmt: skip


@pytest.mark.parametrize("kind", list(TOPS))
@pytest.mark.parametrize("flip", [False, True])
def test_each_pattern_and_its_mirror(kind, flip):
    pts = [220 - x for x in TOPS[kind]] if flip else TOPS[kind]
    b = path(pts)
    (p,) = [x for x in P.find(b) if x["status"] == "complete"]
    assert p["kind"] == (MIRROR[kind] if flip else kind)
    d = 1 if flip else -1
    assert p["side"] == ("buy" if flip else "sell")
    assert (p["entry"] - p["level"]) * d > 0  # a close through the neckline
    assert (p["target"] - p["entry"]) * d > 0 > (p["stop"] - p["entry"]) * d
    # known then: the candles after it change nothing
    assert P.find(b[: p["i"] + 1])[-1]["status"] == "complete"
    assert not [x for x in P.find(b[: p["i"]]) if x["status"] == "complete"]


def test_forming_until_the_close():
    b = path(TOPS["double_top"])
    i = P.find(b)[-1]["i"]
    p = P.find(b[: i - 1])[-1]
    assert (p["status"], p["kind"], p["entry"]) == ("forming", "double_top", None)
    assert p["level"] < b[i - 2].close < p["stop"]


@pytest.mark.parametrize("pts", [
    [100, 130, 115, 140, 125, 150, 135],  # a trend: higher tops
    [130, 130, 115, 130, 108],  # nothing to reverse: price did not rise into it
    [100, 101, 100, 101, 99.5],  # small: inside the noise
    [100, 130, 115, 130, 118],  # the neckline held
])  # fmt: skip
def test_not_a_pattern(pts):
    assert [x for x in P.find(path(pts)) if x["status"] == "complete"] == []


def test_result_and_words():
    down = path([*TOPS["double_top"], 90])
    (r,) = [x for x in P.rows(down, "BTCUSD", 60) if x["kind"] == "double_top"]
    assert r["status"] == "target" and r["end_time"] > r["time"]
    assert len(r["points"]) == 4  # where the move started, top, dip, top
    back = path([*TOPS["double_top"], 140])
    (r,) = [x for x in P.rows(back, "BTCUSD", 60) if x["kind"] == "double_top"]
    assert r["status"] == "stop"
    assert "failed" in P.line(r) and "random entries" in P.line(r)  # its own record
    assert P.past(None) == "too few in the past to judge"
    none = {"symbol": "BTCUSD", "minutes": 240, "candles": 9, "patterns": []}
    assert P.text(none).startswith("BTCUSD 4h: no major reversal pattern")


def test_not_forming_while_the_last_leg_still_runs():
    b = path(TOPS["double_top"])
    second = max(range(80, len(b)), key=lambda k: b[k].high)
    assert P.find(b[: second + 1]) == []


def test_too_few_candles():
    assert P.find([]) == [] and P.find(path([100, 101])[:5]) == []


def test_a_record_for_every_timeframe():
    for m in (15, 60, 240):
        assert P.record("BTCUSD", m, "double_top")["n"] > 10
