"""Series helpers, resampling, and parity of the Python indicator with the web chart's port."""

import json
import math
from pathlib import Path

import pytest

from engine.strategies.bayes import BayesSettings, compute_bayes, warmup_bars
from engine.strategies.ta import Bar, barssince, ema, highest, resample, rma, sma, true_range

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "bayes_parity.json"


def same(a, b):
    return all((math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a, b, strict=True))


def test_helpers_match_pine():
    assert same(sma([1, 2, 3, 4], 2), [math.nan, 1.5, 2.5, 3.5])
    assert same(sma([1, math.nan, 3, 4, 5], 2), [math.nan, math.nan, math.nan, 3.5, 4.5])
    assert same(ema([1, 2, 3, 4, 5], 3), [math.nan, math.nan, 2, 3, 4])
    assert same(rma([1, 2, 3, 4], 2), [math.nan, 1.5, 2.25, 3.125])
    assert same(true_range([5, 7], [4, 6], [4.5, 6.5]), [math.nan, 2.5])
    assert same(highest([1, 3, 2, 5], 2), [math.nan, 3, 3, 5])
    assert same(barssince([False, True, False, False, True]), [math.nan, 0, 1, 2, 0])


def test_resample_aligns_to_midnight():
    day = 1_796_947_200  # a midnight UTC
    one_min = [Bar(day - 600 + 60 * i, 100 + i, 102 + i, 99 + i, 101 + i, 1) for i in range(20)]
    seven = resample(one_min, 7)
    assert [b.time - day for b in seven] == [-720, -300, 0, 420]
    assert seven[0] == Bar(day - 720, 100, 106, 99, 105, 5)
    assert seven[2].volume == 7


def test_settings_from_params_keeps_types():
    s = BayesSettings.from_params({"length": 300.0, "use_adx_gate": "no", "bayes_thr": 1, "x": 1})
    assert s.length == 300 and s.use_adx_gate is True and s.bayes_thr == 1.0
    assert warmup_bars(BayesSettings()) == 1510


@pytest.mark.parametrize("case", range(2))
def test_python_indicator_matches_web_chart(case):
    data = json.loads(FIXTURE.read_text())
    bars = [
        Bar(b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"])
        for b in data["bars"]
    ]
    want = data["cases"][case]
    settings = BayesSettings.from_params(want["settings"])
    r = compute_bayes(bars, settings)
    assert [round(p * 1e9) / 1e9 for p in r.posterior] == pytest.approx(want["posterior"], abs=1e-8)

    def idx(xs):
        return [i for i, v in enumerate(xs) if v]

    for key in ("raw_long", "raw_short", "long_entry", "short_entry", "tp_long", "tp_short"):
        assert idx(getattr(r, key)) == want[key], key
    got_zones = [[z.side, z.top, z.btm, z.loc, z.breaker] for z in r.zones]
    assert got_zones == want["zones"]
