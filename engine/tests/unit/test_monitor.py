"""Trade monitor rules: R progress, near stop / target, breakeven already done."""

from decimal import Decimal as D

from engine.agents.setups.monitor import PositionView, events_for


def pos(mark: str, sl: str | None = "49700", tp: str | None = "50600", long: bool = True):
    return PositionView(
        "BTCUSD",
        long,
        100,
        D(50000),
        D(mark),
        D(sl) if sl else None,
        D(tp) if tp else None,
        7,
        D("0.001"),
    )


def test_events() -> None:
    assert events_for(pos("50100")) == []
    assert events_for(pos("50300")) == ["r1"]  # +1R (300 points)
    assert events_for(pos("50450")) == ["r1", "r15"]
    assert events_for(pos("50560")) == ["r1", "r15", "tp_near"]
    assert events_for(pos("49760")) == ["sl_near"]  # -0.8R
    assert events_for(pos("50300", sl="50000")) == []  # stop already at breakeven
    short = pos("49700", sl="50300", tp="49400", long=False)
    assert events_for(short) == ["r1"] and short.pnl == D("30.000")
    assert events_for(pos("50300", sl=None, tp=None)) == []
