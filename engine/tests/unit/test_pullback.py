"""Key levels from past prices and the pullback setups (with the trend at a level; against it
when a strong level breaks), on constructed candles."""

import math

from engine.autopilot.levels import Level, find_levels, nearest
from engine.autopilot.profiles import PROFILES
from engine.autopilot.pullback import detect, history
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


def bars15(path):
    """15m bars from (open, high, low, close) tuples."""
    return [Bar(i * 900, *ohlc) for i, ohlc in enumerate(path)]


def base_then_impulse(start=90.0, top=110.0):
    path = [(start, start + 0.3, start - 0.3, start)] * 40
    step = (top - start) / 20
    for k in range(20):
        o = start + k * step
        path.append((o, o + step + 0.2, o - 0.2, o + step))
    return path


def test_with_trend_pullback_into_the_zone_closing_strong():
    path = base_then_impulse()
    p = 110.0
    for _ in range(6):  # pulls back about half the move
        path.append((p, p + 0.2, p - 1.6, p - 1.5))
        p -= 1.5
    path.append((p, p + 1.4, p - 0.4, p + 1.2))  # rejection: strong close up
    bars = bars15(path)
    s = detect(bars, len(bars) - 1, 1, [], 1.2)
    assert s is not None and s["status"] == "pullback" and s["side"] == "buy", s
    assert s["stop"] < p - 0.4 and "up trend: pullback of" in s["why"]
    assert "zone of the move" in s["why"]
    # a strong resistance just above blocks it (no room to 1.5R)
    wall = Level(s["entry"] + 1.0, s["entry"] + 0.9, s["entry"] + 1.1, touches=3)
    assert detect(bars, len(bars) - 1, 1, [wall], 1.2) is None
    # no trend: nothing
    assert detect(bars, len(bars) - 1, 0, [], 1.2) is None


def test_counter_trend_momentum_candle_through_a_strong_support():
    path = base_then_impulse()
    p = 110.0
    for _ in range(3):
        path.append((p, p + 0.2, p - 1.3, p - 1.2))
        p -= 1.2
    support = Level(105.5, 105.2, 105.8, touches=3, tests=2, held=2)
    path.append((p, p + 0.1, 103.5, 103.7))  # a big candle down through 105.5, closing low
    bars = bars15(path)
    s = detect(bars, len(bars) - 1, 1, [support], 1.2)
    assert s is not None and s["status"] == "countertrend" and s["side"] == "sell", s
    assert s["stop"] > 105.8 and 1.5 <= s["tp_r"] <= 3.0
    assert "pulling back hard" in s["why"] and "105.5" in s["why"]
    # the same candle through a level that keeps breaking: no trade
    weak = Level(105.5, 105.2, 105.8, touches=2, tests=4, held=1, broke=3)
    assert detect(bars, len(bars) - 1, 1, [weak], 1.2) is None


def test_history_replay_runs_one_trade_at_a_time():
    # 60 days of 1m candles (the 4h EMA 200 trend needs ~33): a slow up trend with regular
    # pullbacks, which the with-trend setup should profit from
    one, p = [], 100.0
    for i in range(60 * 1440):
        drift = 0.004 + 0.02 * math.sin(2 * math.pi * i / 720)
        o, p = p, p + drift
        one.append(Bar(i * 60, o, max(o, p) + 0.02, min(o, p) - 0.02, p))
    prof = PROFILES["BTCUSD"]
    out = history(one, prof, prof.exits, tick=0.01, taker=0.0005, days=20, level_days=10)
    assert set(out) == {"pullback", "countertrend"}
    assert len(out["pullback"]) >= 10 and sum(out["pullback"]) > 0
    assert all(isinstance(r, float) for rs in out.values() for r in rs)
    # too little data for the 4h trend: no trades, no error
    assert history(one[: 20 * 1440], prof, prof.exits, 0.01, 0.0005) == {
        "pullback": [],
        "countertrend": [],
    }
