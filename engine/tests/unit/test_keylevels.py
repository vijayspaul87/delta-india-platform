"""Key levels from past prices (engine/analysis/keylevels.py), on constructed candles."""

import math

from engine.analysis.keylevels import Level, find_levels, nearest
from engine.strategies.ta import Bar


def wave(n=400, mid=105.0, amp=5.0, period=24):
    out = []
    for i in range(n):
        c = mid + amp * math.sin(2 * math.pi * i / period)
        o = mid + amp * math.sin(2 * math.pi * (i - 1) / period)
        out.append(Bar(i * 3600, o, max(o, c) + 0.3, min(o, c) - 0.3, c))
    return out


def test_levels_from_swings_and_how_often_they_held():
    lv = find_levels(wave())
    assert len(lv) == 2
    lo, hi = lv
    assert abs(lo.price - 99.7) < 0.5 and abs(hi.price - 110.3) < 0.5
    assert lo.touches >= 10 and lo.tests >= 5 and lo.held == lo.tests and lo.broke == 0
    assert lo.strong and lo.hold_rate == 1.0
    assert nearest(lv, 105, "below") is lo and nearest(lv, 105, "above") is hi
    assert nearest(lv, 99, "below") is None


def test_a_level_that_keeps_breaking_is_not_strong():
    weak = Level(100, 99.8, 100.2, touches=2, tests=4, held=1, broke=3)
    assert weak.hold_rate == 0.25 and not weak.strong
    assert Level(100, 99.8, 100.2, touches=3).strong  # three swings, not retested yet
