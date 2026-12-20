"""The clubbed strategy's rule (engine/analysis/club.py): a confluence idea with the 4h trend,
after the 4h structure broke against it."""

import math

from engine.analysis import club
from engine.strategies.ta import Bar

H4 = 240 * 60


def _one(closes: list[float]) -> list[Bar]:
    """1m candles from 4h closes: each 4h candle is flat minutes at its close (with a small
    wick), so the 4h bars are exactly these closes."""
    out = []
    for i, c in enumerate(closes):
        for m in range(240):
            out.append(Bar(i * H4 + m * 60, c, c + 0.2, c - 0.2, c, 1.0))
    return out


def _pullback() -> list[float]:
    # a zigzag up (swing lows on the way), then a drop through the last swing low that stays
    # well above the EMA 50, then sideways
    up = [100 + i + 3 * math.sin(i * math.pi / 6) for i in range(120)]
    drop = [up[-1] - 4 * k for k in range(1, 4)]
    return up + drop + [drop[-1] + 0.1 * k for k in range(6)]


def test_rule_is_trend_with_and_structure_against():
    assert club.club_ok("buy", 1, -1) and club.club_ok("sell", -1, 1)
    assert not club.club_ok("buy", 1, 1) and not club.club_ok("buy", -1, -1)
    assert not club.club_ok("sell", 1, -1) and not club.club_ok("buy", 0, -1)
    assert not club.club_ok("buy", 1, 0)


def test_state_is_known_only_at_the_4h_close():
    closes = _pullback()
    one = _one(closes)
    at = club.club_state(one)
    # in the zigzag up: trend up, structure up -> no club
    assert at(110 * H4) == (1, 1)
    # the break below the swing low is known when its 4h candle has closed, not before
    brk = next(i for i in range(120, len(closes)) if at((i + 1) * H4) == (1, -1))
    assert at((brk + 1) * H4 - 60) == (1, 1)
    end = one[-1].time + 60
    assert at(end) == (1, -1)  # still above the EMA 50, structure down: a deep pullback
    sigs = [
        {"status": "confluence", "side": "buy", "close_time": end},
        {"status": "confluence", "side": "sell", "close_time": end},
        {"status": "confluence", "side": "buy", "close_time": 110 * H4},
        {"status": "retest", "side": "buy", "close_time": end},
    ]
    assert club.club_filter(one, sigs) == [sigs[0]]


def test_words_for_jarvis():
    d = {"symbol": "BTCUSD", "ema": "up", "structure": "down", "side": "buy"}
    assert "a 30m confluence BUY idea now would be a club trade" in club.describe(d)
    none = {"symbol": "BTCUSD", "ema": "up", "structure": "up", "side": None}
    assert "No club setup" in club.describe(none)
    assert "no club read" in club.describe({"symbol": "X", "note": "needs candles"})
