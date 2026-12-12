from decimal import Decimal as D

from engine.common.trading.brackets import bracket_prices


def test_default_stop_and_ratio():
    sl, tp = bracket_prices("buy", D(50000), stop_pct=D("0.25"), reward_risk=D(2), tick=D("0.5"))
    assert (sl, tp) == (D("49875.0"), D("50250.0"))
    sl, tp = bracket_prices("sell", D(50000), stop_pct=D("0.25"), reward_risk=D(5), tick=D("0.5"))
    assert (sl, tp) == (D("50125.0"), D("49375.0"))


def test_given_stop_sets_the_distance():
    sl, tp = bracket_prices("buy", D(3000), stop_pct=D(1), reward_risk=D(2), stop=D(2990),
                            tick=D("0.05"))  # fmt: skip
    assert (sl, tp) == (D(2990), D("3020.00"))
