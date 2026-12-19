"""The bounce filter: no new shorts while price bounces in a 4h downtrend, until a 15m lower
high forms; no new longs while it pulls back in a 4h uptrend, until a 15m higher low."""

from engine.common.trading.entryguard import BOUNCE_ATR, bounce_check
from engine.strategies.ta import Bar


def bars(path: list[float], w: float = 20.0) -> list[Bar]:
    """15m bars whose close follows `path`, each `w` high-low."""
    return [Bar(i * 900, c, c + w / 2, c - w / 2, c, 0.0) for i, c in enumerate(path)]


DOWN = [46_000 - i * 50 for i in range(40)]  # falls to 44,050
UP = [44_100 + i * 60 for i in range(1, 30)]  # bounces 1,740 up (higher lows)


def test_blocks_shorts_while_a_bounce_makes_higher_lows():
    why = bounce_check(bars(DOWN + UP), 300.0, -1)  # 1,740 > 1.5 x 300
    assert why and why.startswith("bounce filter: up") and "4h downtrend" in why


def test_no_block_outside_a_downtrend_or_for_a_small_rise():
    assert bounce_check(bars(DOWN + UP), 300.0, 1) is None  # 4h trend up
    assert bounce_check(bars(DOWN + UP), 300.0, 0) is None  # no clear trend
    small = DOWN + UP[:5]  # 300 up: under 1.5 ATR
    assert bounce_check(bars(small), 300.0, -1) is None
    assert BOUNCE_ATR == 1.5


def test_a_15m_lower_high_ends_the_bounce():
    # up to 45,800, a pivot high, dips, a lower pivot high at 45,700, then drifting lower
    top = [45_800, 45_600, 45_500, 45_650, 45_700, 45_550, 45_450, 45_400]
    path = DOWN + [44_100 + i * 100 for i in range(1, 17)] + top
    assert bounce_check(bars(path), 300.0, -1) is None


def mirror(path: list[float]) -> list[float]:
    return [90_000 - p for p in path]  # the same moves upside down


def test_uptrend_pullback_blocks_longs_until_a_higher_low():
    up_then_drop = mirror(DOWN + UP)  # rallies to a 45,960 high, then drops (lower highs)
    why = bounce_check(bars(up_then_drop), 300.0, 1, "buy")
    assert why and why.startswith("bounce filter: down") and "4h uptrend" in why
    assert "45,960.0 high" in why and "no longs until a 15m higher low" in why
    assert bounce_check(bars(up_then_drop), 300.0, -1, "buy") is None  # not an uptrend
    assert bounce_check(bars(up_then_drop), 300.0, 1, "sell") is None  # shorts are fine
    # a 15m higher low ends the pullback
    top = [45_800, 45_600, 45_500, 45_650, 45_700, 45_550, 45_450, 45_400]
    path = mirror(DOWN + [44_100 + i * 100 for i in range(1, 17)] + top)
    assert bounce_check(bars(path), 300.0, 1, "buy") is None
    # and the downtrend rule does not hold longs
    assert bounce_check(bars(DOWN + UP), 300.0, -1, "buy") is None
