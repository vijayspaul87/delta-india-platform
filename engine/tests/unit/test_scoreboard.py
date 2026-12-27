"""The exit scoreboard's versions and how sure it is."""

from engine.analysis import evolve
from engine.analysis import evolve_rules as R
from engine.analysis import scoreboard as S


def test_versions():
    v = S.versions()
    assert len(v) == 13 and all(R.valid(x) for x in v.values())
    assert S.label(v[evolve.key(R.BASE)]) == "its own exits"
    two = {**R.BASE, "trail": 1.5, "flip": 1.0}
    assert len(S.versions(two)) == 14 and len(S.versions({**R.BASE, "trail": 1.5})) == 13
    assert S.label(two) == ("trailing stop further behind (1.5x) and leave when the 4h trend turns")


def test_sure_only_over_weeks():
    up = [0.2, 0.3, 0.1]
    assert S.verdict(up * 3, [1, 2, 3] * 3) == "early"  # too few ideas
    assert S.verdict(up * 20, [1] * 60) == "early"  # one week, however many ideas
    assert S.verdict(up * 20, [i // 20 for i in range(60)]) == "luck"  # three weeks
    weeks = [i // 6 for i in range(60)]
    assert S.verdict([x + 0.01 * (i // 6 % 3) for i, x in enumerate(up * 20)], weeks) == "ahead"
    assert S.verdict([-x - 0.01 * (i // 6 % 3) for i, x in enumerate(up * 20)], weeks) == "behind"
    assert S.verdict([(-1) ** (i // 6) * 0.5 for i in range(60)], weeks) == "luck"
    assert S.weekly_t([], []) == 0 and S.weekly_t([1.0], [1]) == 0
