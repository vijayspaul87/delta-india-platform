"""The self-improvement engine's fence and its judge."""

import random

from engine.agents.setups.bot import D, paper_exit_trail
from engine.analysis import evolve as E
from engine.analysis import evolve_rules as R


def test_the_fence():
    assert R.valid(R.BASE)
    for k, vals in R.STEPS.items():
        assert R.BASE[k] in vals
    # every version keeps a stop and a trail; no setting names a size, a risk or a target
    assert min(R.STEPS["stop"]) > 0 and min(R.STEPS["trail"]) > 0 and min(R.STEPS["start"]) > 0
    assert set(R.STEPS) == {"trail", "start", "be", "flip", "stop"}
    for bad in ({**R.BASE, "stop": 3.0}, {**R.BASE, "trail": 0.0}, {**R.BASE, "size": 2.0},
                {"stop": 1.0}):  # fmt: skip
        assert not R.valid(bad)
    # one small step on one setting, never out of the fence, wherever it stands
    x = R.BASE
    rng = random.Random(1)  # noqa: S311
    for _ in range(200):
        for _, y in R.moves(x):
            assert R.valid(y) and sum(y[k] != x[k] for k in x) == 1
        x = rng.choice(R.moves(x))[1]


def test_judge_looks_twice_and_wants_proof():
    good = [0.5, 0.3, 0.6, 0.1] * 10
    assert R.judge(good[:19]) == "testing"
    assert R.judge(good[:20]) == "keep"
    assert R.judge([-0.1, 0.05] * 10) == "drop"
    maybe = [2.0, -1.6] * 10  # +0.2R but far from sure
    assert R.judge(maybe) == "testing" and R.judge(maybe * 2) == "drop"
    assert R.judge([0.0] * 20) == "drop"  # makes no difference
    # between the looks a lucky run does not count
    assert R.judge(maybe + [3.0] * 10) == "testing"
    assert R.judge_watch([0.1] * 19) == "watching"
    assert R.judge_watch([0.1] * 20) == "good" and R.judge_watch([-0.1] * 20) == "back"


def test_luck_rarely_passes():
    rng = random.Random(7)  # noqa: S311
    kept = sum(R.judge([rng.gauss(0, 1) for _ in range(40)]) == "keep" for _ in range(3000))
    assert kept / 3000 < 0.09


def test_pick_learns_from_its_trials():
    a, b = ("trail+", R.BASE, [0.1] * 20), ("stop+", R.BASE, [0.1] * 20)
    assert R.pick([a, b], {})[0] == "trail+"
    assert R.pick([a, b], {"trail+": (0, 4), "stop+": (2, 3)})[0] == "stop+"
    assert R.pick([("trail+", R.BASE, [-0.3] * 20)], {}) is None
    assert R.pick([(k, x, []) for k, x in R.moves(R.BASE)], {})[0] == "trail+"  # let winners run


def test_replay_is_the_paper_bots_own_exit():
    rng = random.Random(3)  # noqa: S311
    for n in range(60):
        side = "buy" if n % 2 else "sell"
        own = {"stop0": "99" if n % 2 else "101", "atr": "1", "mult": 1.0, "after_r": 1, "be_r": 0}
        x = rng.choice(R.moves(rng.choice(R.moves(R.BASE))[1]))[1] | {"flip": 0.0}
        ex = E.dress(side, 100.0, own, x)
        assert (float(ex["stop0"]) < 100) == (side == "buy")
        p, bars = 100.0, []
        for i in range(400):
            q = p + rng.gauss(0, 0.2)
            bars.append((i * 60, max(p, q) + 0.05, min(p, q) - 0.05, q))
            p = q
        run = E.Replay(side, 100.0, ex, None)
        run.feed(bars[:150])
        run.feed(bars[150:])
        res, price, stop = paper_exit_trail(
            side, D(100), D(1000 if n % 2 else 1), ex,
            [(D(str(h)), D(str(lo))) for _, h, lo, _ in bars],
        )  # fmt: skip
        assert (run.exit is None) == (res is None)
        assert abs((run.exit or run.stop) - float(price or stop)) < 1e-6
        # versions start from the bot's own exits again, not from the last version
        assert E.dress(side, 100.0, ex, dict(R.BASE))["stop0"] == own["stop0"]


def test_leaves_when_the_trend_turns():
    ex = E.dress("buy", 100.0, {"stop0": "95", "atr": "5", "mult": 1.0}, {**R.BASE, "flip": 1.0})
    run = E.Replay("buy", 100.0, ex, 120)
    run.feed([(0, 101, 100, 101), (60, 102, 101, 101.5), (120, 90, 80, 85)])
    assert run.exit == 101.5  # the last price before the turn, not the fall after it
    path = [(100, 1), (200, 0), (300, -1), (400, 1)]
    assert E.turned(path, "buy", 100) == 300 and E.turned(path, "sell", 300) == 400
