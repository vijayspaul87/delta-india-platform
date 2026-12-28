"""The calm-month rule: the last 28 days' spread against the middle of the past year's."""

from statistics import median, pstdev

from engine.analysis import calm as C


def path(n, wide, last_wide):
    """Hourly closes that swing by `wide` and, in the last 28 days, by `last_wide`."""
    return [100 + (last_wide if i >= n - C.WIN else wide) * (1 if i % 2 else -1) for i in range(n)]


def test_the_measure_is_the_tested_one():
    c = [60_000 + (i * 37 % 911) - (i % 5) * 120 for i in range(4000)]
    v = C.spread(c)
    assert v[C.WIN - 2] is None
    for k in (C.WIN - 1, 1500, 3999):
        assert abs(v[k] - pstdev(c[k - C.WIN + 1 : k + 1]) / c[k]) < 1e-9
    j = C.judge(c)
    assert j["usual"] == round(median(x for x in v if x is not None) * 100, 2)


def test_calm_wild_and_not_known():
    assert C.judge(path(5000, 2, 0.5))["calm"] is True
    assert C.judge(path(5000, 0.5, 2))["calm"] is False
    short = C.judge(path(C.WIN + C.MIN_KNOWN - 2, 2, 0.5))  # an hour less than 90 days of it
    assert short["calm"] is None and "not known yet" in C.words(short)
    assert C.judge(path(C.WIN + C.MIN_KNOWN, 2, 0.5))["calm"] is True
    assert C.judge([])["calm"] is None


def test_holes_are_not_mistaken_for_calm():
    c = path(5000, 0.5, 2)
    holes = [None if i > 4700 and i % 3 else x for i, x in enumerate(c)]
    assert C.judge(holes)["calm"] is None  # too many missing hours
    few = [None if i % 40 == 7 else x for i, x in enumerate(c)]
    assert C.judge(few)["calm"] is False
