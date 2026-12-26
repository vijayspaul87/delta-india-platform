"""The rule language: what it refuses, no look-ahead, mirrored sides, exits and fees."""

import itertools
import math
import random

import pytest

from engine.agents.setups.bot import D, paper_exit_trail
from engine.strategies import rules as R
from engine.strategies.ta import Bar

BASE = {"symbol": "BTCUSD", "tf": 60, "side": "both", "when": [{"is": "breakout", "n": 20}],
        "stop_atr": 2, "target_r": 0, "be_r": 0, "trail_atr": 5, "trail_after_r": 1}  # fmt: skip


def walk(days=60, seed=1, base=50_000.0):
    g, px, out = random.Random(seed), base, []  # noqa: S311
    for i in range(days * 288):
        o = px
        px *= 1 + g.gauss(0, 0.0012) + 0.0002 * math.sin(i / 700)
        hi, lo = max(o, px) * (1 + abs(g.gauss(0, 4e-4))), min(o, px) * (1 - abs(g.gauss(0, 4e-4)))
        out.append(Bar(1_700_006_400 + i * 300, o, hi, lo, px, 10 + g.random() * 20))
    return out


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"tf": 5}, "tf"),
        ({"symbol": "ETHUSD"}, "symbol"),
        ({"side": "up"}, "side"),
        ({"when": []}, "when"),
        ({"when": [{"is": "__import__('os')"}]}, "unknown condition"),
        ({"when": [{"is": "breakout", "n": 1000}]}, "breakout.n"),
        ({"when": [{"is": "breakout"}]}, "breakout.n"),
        ({"when": [{"is": "breakout", "n": True}]}, "breakout.n"),
        ({"when": [{"is": "trend_4h"}] * 2}, "twice"),
        ({"stop_atr": 0.1}, "stop_atr"),
        ({"stop_atr": float("nan")}, "stop_atr"),
        ({"trail_atr": 0}, "needs a target"),
        ({"target_r": 0.5}, "at least 1"),
        ({"hours_utc": [25]}, "hours_utc"),
    ],
)
def test_refuses_what_is_outside_the_language(change, why):
    with pytest.raises(R.BadRule, match=why):
        R.check({**BASE, **change})


def test_one_clean_form_per_idea():
    a = R.check({**BASE, "extra": "x", "when": [{"is": "trend_4h", "n": 9}, *BASE["when"]]})
    b = R.check({**BASE, "when": [*BASE["when"], {"is": "trend_4h"}]})
    assert R.same(a) == R.same(b) and "extra" not in a
    assert "highest high of the 20 bars before" in R.words(a)
    assert R.words(a).endswith("Stop 2 ATR, no fixed target, trailing 5 ATR from +1R.")


def test_every_condition_reads_only_the_past_and_mirrors():
    bars = walk()
    top = max(b.high for b in bars) + min(b.low for b in bars)
    flip = [Bar(b.time, top - b.open, top - b.low, top - b.high, top - b.close, b.volume)
            for b in bars]  # fmt: skip
    g, t0 = random.Random(3), bars[0].time  # noqa: S311
    fund = [(t0 + h * 3600, round(g.gauss(0, 0.01), 5)) for h in range(60 * 24)]
    oi = [(t, 1000 * (1 + 0.1 * math.sin(k / 9))) for k, (t, _) in enumerate(fund)]
    full, seen = R.Chart(bars, {"FUNDING": fund, "OI": oi}), set()
    mirror = R.Chart(flip, {"FUNDING": [(t, -v) for t, v in fund], "OI": oi})
    end = t0 + 45 * 86400 - R.FLOW_LAG_S  # what was known when the last candle closed
    cut = R.Chart(bars[: 45 * 288], {"FUNDING": [x for x in fund if x[0] <= end],
                                     "OI": [x for x in oi if x[0] <= end]})  # fmt: skip
    for w, (_, nums) in R.WORDS.items():
        c = {"is": w} | ({"n": 14} if "n" in nums else {})
        c |= (
            {
                "x": {
                    "rsi_below": 40,
                    "rsi_above": 60,
                    "squeeze": 0.95,
                    "funding_low": 40.3,
                    "funding_high": 60.3,
                }.get(w, 1.0)
            }
            if "x" in nums
            else {}
        )
        for i in range(300, 45 * 24, 7):
            for d in (1, -1):
                got = R._true(full, 60, c, i, d)
                assert got == R._true(cut, 60, c, i, d), (w, i)  # later candles change nothing
                assert got == R._true(mirror, 60, c, i, -d), (w, i)
                if got:
                    seen.add(w)
    assert seen >= set(R.WORDS) - {"trend_4h", "against_4h"}  # those need 200 4h candles


def test_funding_is_paid_at_each_settlement():
    t0 = 1_700_006_400  # 00:00 UTC
    h = 3600
    rates = [(t0 + k * h, 0.01) for k in range(49)]
    # bitcoin settles at 00, 08 and 16 UTC, gold every four hours
    assert R.funding_paid(rates, "BTCUSD", 1, t0 + h, t0 + 25 * h) == pytest.approx(3e-4)
    assert R.funding_paid(rates, "BTCUSD", -1, t0 + h, t0 + 25 * h) == pytest.approx(-3e-4)
    assert R.funding_paid(rates, "XAUTUSD", 1, t0 + h, t0 + 25 * h) == pytest.approx(6e-4)
    assert R.funding_paid(rates, "BTCUSD", 1, t0 + h, t0 + 7 * h) == 0  # out before the settlement
    # no rate stored: a buy pays a cautious guess, a sell gets nothing
    assert R.funding_paid([], "BTCUSD", 1, t0 + h, t0 + 25 * h) == pytest.approx(6e-4)
    assert R.funding_paid([], "BTCUSD", -1, t0 + h, t0 + 25 * h) == 0


def test_flow_missing_or_old_is_never_true():
    bars = walk(days=40)
    t0 = bars[0].time
    flat = [(t0 + h * 3600, 0.01) for h in range(40 * 24)]
    up = [(t, 100.0 + h) for h, (t, _) in enumerate(flat)]
    none, ch = R.Chart(bars), R.Chart(bars, {"FUNDING": flat, "OI": up})
    gap = R.Chart(bars, {"OI": up[:-10]})  # the last ten hours were not stored
    i = len(ch.bars(60)) - 1
    for w in R.FLOW:
        c = {"is": w, "x": 40 if w != "funding_high" else 60} | ({"n": 5} if w[:2] == "oi" else {})
        assert not any(R._true(none, 60, c, i, d) for d in (1, -1))
    assert ch.funding_rank(60)[i] == 50  # always the same rate: nobody is crowded
    rise = {"is": "oi_up", "n": 5, "x": 0.3}
    assert R._true(ch, 60, rise, i, 1) and R._true(ch, 60, rise, i, -1)
    assert not R._true(gap, 60, rise, i, 1)
    # the sample of the candle's own close is not used: it is not known yet at that moment
    assert ch.oi(60)[i] == up[i][1]


def test_a_trade_pays_fees_and_a_stop_is_minus_one_and_more():
    ch = R.Chart(walk())
    spec = R.check(BASE | {"trail_atr": 0, "target_r": 2})
    t0, t1 = ch.t5[0] + 10 * 86400, ch.t5[-1]
    out = R.trades(ch, spec, t0, t1, 0.0002, 0.0005)
    no_funding = R.Chart(ch.b5, {"FUNDING": [(t, 0.0) for t in range(t0, t1, 3600)]})
    free = R.trades(no_funding, spec, t0, t1, 0, 0, slip=0, gst=0)
    assert len(out) > 10 and {t["why"] for t in out} == {"sl", "tp"}
    assert all(t["r"] < -1 for t in out if t["why"] == "sl")
    assert all(t["r"] == pytest.approx(2) for t in free if t["why"] == "tp")
    assert all(a["exit"] <= b["time"] for a, b in itertools.pairwise(out))  # one at a time


@pytest.mark.parametrize("exits", [{}, {"be_r": 1, "target_r": 3}, {"trail_after_r": 0}])
def test_the_paper_book_exits_like_the_test(exits):
    """Each tested trade replayed by the paper bot's own exit code on the same candles."""
    bars = walk(seed=3)  # and without funding, which the desk takes off the paper book's R later
    hours = range(bars[0].time - 3600, bars[-1].time + 3600, 3600)
    ch = R.Chart(bars, {"FUNDING": [(t, 0.0) for t in hours]})
    spec = R.check(BASE | exits)
    n = 0
    for t in R.trades(ch, spec, ch.t5[0] + 10 * 86400, ch.t5[-1], 0, 0, slip=0, gst=0):
        i = next(i for i, b in enumerate(ch.bars(60)) if b.time + 3600 == t["time"])
        s = R.signal_at(ch, spec, i)
        d = 1 if s["side"] == "buy" else -1
        r = abs(s["entry"] - s["stop"])
        tp = s["entry"] + d * r * (spec["target_r"] or 1000)
        k = ch.t5.index(t["time"])
        res, px, _ = paper_exit_trail(
            s["side"], D(str(s["entry"])), D(str(tp)),
            {"stop0": str(s["stop"]), "atr": s["atr"], "mult": spec["trail_atr"],
             "after_r": spec["trail_after_r"], "be_r": spec["be_r"]},
            [(D(str(b.high)), D(str(b.low))) for b in ch.b5[k:]],
        )  # fmt: skip
        assert res == t["why"]
        assert (float(px) - s["entry"]) * d / r == pytest.approx(t["r"], abs=0.02)
        n += 1
    assert n > 5
