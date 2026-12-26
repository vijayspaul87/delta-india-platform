"""The record of a book, the size for a risk and gold's closed hours."""

from datetime import UTC, datetime

from engine.analysis.record import readiness, stats
from engine.common.trading.products import gold_closed, size_for


def test_stats_and_readiness() -> None:
    s = stats([2.0, -1.0, 2.0, -1.0])
    assert (s["trades"], s["avg_r"], s["win_rate"], s["pf"]) == (4, 0.5, 50.0, 2.0)
    assert readiness([1.0, -1.0, 1.5] * 20)["ready"]
    young = readiness([1.0, -1.0, 1.5] * 5)
    assert not young["ready"] and not young["checks"][0]["ok"]  # too few trades
    # good only in its first half: not ready
    assert not readiness([1.0] * 40 + [-0.2] * 40)["ready"]
    assert stats([])["avg_r"] is None and not readiness([])["ready"]


def test_size_follows_each_contract() -> None:
    assert size_for(5, 500, 0.001) == 10
    assert size_for(5, 20, 0.001) == 250
    assert size_for(5, 0, 0.001) == 0


def test_gold_market_hours() -> None:
    assert gold_closed(datetime(2026, 12, 19, 12, tzinfo=UTC))  # Saturday
    assert gold_closed(datetime(2026, 12, 18, 21, 30, tzinfo=UTC))  # Friday night
    assert gold_closed(datetime(2026, 12, 20, 21, tzinfo=UTC))  # Sunday before 22:00
    assert gold_closed(datetime(2026, 12, 20, 22, 5, tzinfo=UTC)) is None  # Sunday reopen
    assert "daily break" in (gold_closed(datetime(2026, 12, 16, 21, 10, tzinfo=UTC)) or "")
    assert gold_closed(datetime(2026, 12, 16, 10, tzinfo=UTC)) is None
