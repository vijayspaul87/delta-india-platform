"""Time Machine (engine/common/trading/timemachine.py) on made-up bars."""

import random
from datetime import UTC, datetime

from engine.common.trading.timemachine import Bar, Plan, check_plan, simulate, verdict

T0 = 1_700_000_100 - 1_700_000_100 % 300


def walk(drift=0.0, days=20, seed=1):
    r = random.Random(seed)  # noqa: S311
    bars, px = [], 100_000.0
    for i in range(days * 288):
        o = px
        c = px * (1 + drift + r.gauss(0, 0.0015))
        h = max(o, c) * (1 + abs(r.gauss(0, 0.0004)))
        lo = min(o, c) * (1 - abs(r.gauss(0, 0.0004)))
        bars.append(Bar(T0 + i * 300, o, h, lo, c))
        px = c
    return bars


START = datetime.fromtimestamp(T0 + 20 * 288 * 300, UTC)


def test_plans_must_make_sense():
    assert check_plan(Plan(True, 100, 99, 102)) is None
    assert check_plan(Plan(True, 100, 101, 102)) == "a long needs stop < entry < target"
    assert check_plan(Plan(False, 100, 99, 98)) == "a short needs target < entry < stop"


def test_same_plan_same_numbers_and_the_parts_add_up():
    bars = walk()
    a = simulate(bars, Plan(True, 100_000, 99_000, 102_000), start=START, hours=8, replays=2000)
    b = simulate(bars, Plan(True, 100_000, 99_000, 102_000), start=START, hours=8, replays=2000)
    assert a == b  # seeded
    assert abs(a["target_first"] + a["stop_first"] + a["neither"] - 100) < 0.2
    assert a["rr"] == 2.0 and a["end_p5"] <= a["end_p50"] <= a["end_p95"]
    assert a["history"]["days"] >= 18  # the real past days from this time of day
    assert "not a prediction" in a["text"]


def test_a_trend_shows_up_and_the_verdict_is_honest():
    up = walk(drift=0.0004)
    long = simulate(up, Plan(True, 100_000, 99_000, 101_000), start=START, hours=24, replays=2000)
    short = simulate(up, Plan(False, 100_000, 101_000, 99_000), start=START, hours=24,
                     replays=2000)  # fmt: skip
    assert long["avg_r"] > 0.15 > -0.15 > short["avg_r"]
    assert long["verdict"] == "Strongly toward the target"
    assert short["verdict"] == "Strongly toward the stop"
    assert verdict(0.02) == "No real edge either way: close to a coin flip"
    assert verdict(-0.08) == "Leans toward the stop"


def test_a_bar_touching_both_counts_as_the_stop():
    # every bar swings 3% both ways: stop and target (2% away) are both touched at once
    bars = [Bar(T0 + i * 300, 100.0, 103.0, 97.0, 100.0) for i in range(6 * 288)]
    o = simulate(bars, Plan(True, 100, 98, 102), start=datetime.fromtimestamp(T0 + 6 * 288 * 300,
                 UTC), hours=2, replays=200)  # fmt: skip
    assert o["stop_first"] == 100.0 and o["avg_r"] == -1.0


async def test_both_sides_match_two_single_asks_on_one_load(monkeypatch):
    """odds_both (the chart card) = odds() for the long and for the short, one bar load."""
    from engine.common.trading import timemachine as tm

    bars = walk(drift=0.0002)
    loads = []

    async def fake_load(pool, symbol, now, days=tm.DAYS):
        loads.append(symbol)
        return bars

    monkeypatch.setattr(tm, "load_bars", fake_load)
    px = bars[-1].c
    both = await tm.odds_both(None, "BTCUSD", entry=px, stop_dist=px * 0.004,
                              target_dist=px * 0.008, hours=4, now=START)  # fmt: skip
    assert loads == ["BTCUSD"]
    lo = await tm.odds(None, "BTCUSD", long=True, entry=px, stop=px - px * 0.004,
                       target=px + px * 0.008, hours=4, now=START)  # fmt: skip
    sh = await tm.odds(None, "BTCUSD", long=False, entry=px, stop=px + px * 0.004,
                       target=px - px * 0.008, hours=4, now=START)  # fmt: skip
    for k in ("target_first", "stop_first", "neither", "avg_r", "verdict"):
        assert both["long"][k] == lo[k] and both["short"][k] == sh[k], k
    # an up-drift helps the long more than the short
    assert both["long"]["avg_r"] > both["short"]["avg_r"]
    assert "error" in await tm.odds_both(None, "BTCUSD", entry=px, stop_dist=0,
                                         target_dist=1, now=START)  # fmt: skip
    assert "error" in await tm.odds_both(None, "BTCUSD", entry=100, stop_dist=100,
                                         target_dist=1, now=START)  # fmt: skip

    async def few(pool, symbol, now, days=tm.DAYS):
        return bars[:100]

    monkeypatch.setattr(tm, "load_bars", few)
    out = await tm.odds_both(None, "BTCUSD", entry=px, stop_dist=10, target_dist=20, now=START)
    assert "not enough BTCUSD" in out["error"]
