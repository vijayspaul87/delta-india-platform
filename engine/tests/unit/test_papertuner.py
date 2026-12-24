"""The paper tuner's acceptance rule (engine/analysis/papertuner.py, tuneup.passes)."""

import pytest

from engine.analysis import papertuner as P
from engine.analysis import tuneup

BASE = {"all": {"trades": 40, "avg_r": 0.2, "max_dd_pct": 4.0}, "first": 0.1, "second": 0.3}


def variant(**kw):
    return {"knob": "trail_atr", "from": 10.0, "to": 8.0, "gain": 0.15, "trades": 42,
            "avg_r": 0.35, "first": 0.2, "second": 0.5, "max_dd_pct": 4.5} | kw  # fmt: skip


def pick(*rows, banned=frozenset()):
    got = P.winners("mtf_trend", "BTCUSD", {"base": BASE, "tried": list(rows)}, set(banned))
    return got[0] if got else None


def test_a_variant_better_everywhere_is_taken() -> None:
    assert tuneup.passes(BASE, variant())
    assert pick(variant()) == variant()


@pytest.mark.parametrize(
    "bad",
    [
        {"trades": tuneup.MIN_TRADES - 1},  # too few trades
        {"gain": tuneup.MIN_GAIN - 0.01},  # not a real gain
        {"first": 0.1},  # only as good in the first half
        {"second": 0.29},  # worse in the second half: one lucky stretch
        {"max_dd_pct": 4.0 * tuneup.DD_SLACK + 1.1},  # a deeper drawdown
    ],
)
def test_one_broken_rule_keeps_the_settings(bad) -> None:
    assert not tuneup.passes(BASE, variant(**bad))
    assert pick(variant(**bad)) is None


def test_the_best_allowed_winner_and_no_undone_change_again() -> None:
    better = variant(to=6.0, gain=0.25)
    assert pick(variant(), better) == better
    assert pick(variant(), better, banned={("trail_atr", 6.0)}) == variant()
    assert pick(better, banned={("trail_atr", 6.0)}) is None
    # a value the strategy's own form refuses is never saved
    assert pick(variant(to=-5.0, gain=0.9), variant()) == variant()


def test_only_exit_and_filter_knobs_are_searched() -> None:
    """Never the size, the symbol or the caps."""
    assert set(tuneup.EXIT_KNOBS) | set(tuneup.ENTRY_KNOBS) == {
        "trail_atr",
        "breakeven_r",
        "rr",
        "value_area_days",
        "strong_close",
    }
