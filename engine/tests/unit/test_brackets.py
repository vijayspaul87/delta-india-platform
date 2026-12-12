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


def test_guard_protective_prices() -> None:
    from decimal import Decimal as D

    from engine.common.trading.guard import protective_prices

    sl, tp, notes = protective_prices(True, D(100), D(101), D(1), D(2))
    assert (sl, tp, notes) == (D("99.00"), D("102.00"), [])
    # already past the stop: protect from the current price
    sl, tp, notes = protective_prices(True, D(100), D("98.5"), D(1), D(2))
    assert sl == D("97.50") and tp == D("102.00") and "past the usual stop" in notes[0]
    # short past the target; stop kept inside liquidation
    sl, tp, notes = protective_prices(False, D(100), D(97), D(5), D(2), liquidation=D(103))
    assert tp == D("95.00") and sl < D(103) and len(notes) == 2
