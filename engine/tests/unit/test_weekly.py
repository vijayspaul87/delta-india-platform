"""Weekly report maths: win rate, averages, profit factor."""

from decimal import Decimal as D

from engine.agents.alerts.weekly import money, trade_stats


def test_trade_stats() -> None:
    s = trade_stats([D(100), D(-50), D(20)])
    assert s["n"] == 3 and s["wins"] == 2 and s["net"] == D(70) and s["win_rate"] == 67
    assert s["avg_win"] == D(60) and s["avg_loss"] == D(-50) and s["profit_factor"] == D("2.4")
    assert trade_stats([D(5)])["profit_factor"] is None  # no losses: undefined, not infinite
    empty = trade_stats([])
    assert empty["n"] == 0 and empty["win_rate"] is None and empty["net"] == 0


def test_money() -> None:
    assert money(D("1234.5")) == "+$1,234.50"
    assert money(D(-3)) == "-$3.00"
    assert money(None) == "—"
