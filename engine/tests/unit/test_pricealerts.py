"""Price alerts: a crossing is the previous mark on one side of the level and the new one on
the other side (or on it)."""

from decimal import Decimal as D

from engine.common.trading.pricealerts import crossed


def test_crossed_both_ways_and_touch() -> None:
    assert crossed(D(99), D(101), D(100))  # up through
    assert crossed(D(101), D(99), D(100))  # down through
    assert crossed(D(99), D(100), D(100))  # up onto it
    assert crossed(D(101), D(100), D(100))  # down onto it


def test_not_crossed() -> None:
    assert not crossed(D(98), D(99), D(100))  # still below
    assert not crossed(D(102), D(101), D(100))  # still above
    assert not crossed(D(100), D(101), D(100))  # moving away from it
    assert not crossed(D(100), D(100), D(100))
