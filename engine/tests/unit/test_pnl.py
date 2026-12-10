from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.pnl import closed_positions

T0 = datetime(2026, 1, 1, tzinfo=UTC)
CV = {"BTCUSD": (D("0.001"), False), "BTCINV": (D("1"), True)}


def f(side, size, price, m, sym="BTCUSD"):
    return {
        "symbol": sym,
        "side": side,
        "size": size,
        "price": price,
        "ts": T0 + timedelta(minutes=m),
    }


def test_long_round_trip_with_scale_in_and_partial_exits():
    out = closed_positions(
        [
            f("buy", 10, "50000", 0),
            f("buy", 10, "51000", 1),
            f("sell", 5, "52000", 2),
            f("sell", 15, "50000", 3),
        ],
        CV,
    )
    assert len(out) == 1
    p = out[0]
    assert p.direction == 1 and p.size == 20 and p.entry_price == D("50500")
    # 5 * .001 * 1500 + 15 * .001 * -500 = 7.5 - 7.5
    assert p.realized_pnl == D("0.0") and p.fills == 4
    assert p.exit_price == D("50500")
    assert p.as_dict()["duration_s"] == 180


def test_short_trip_and_flip_opens_new_trip():
    out = closed_positions(
        [f("sell", 10, "50000", 0), f("buy", 15, "49000", 1), f("sell", 5, "49500", 2)], CV
    )
    assert [p.direction for p in out] == [-1, 1]
    assert out[0].realized_pnl == D("10.000")  # 10 * .001 * 1000
    assert out[1].realized_pnl == D("2.500") and out[1].size == 5


def test_open_position_not_reported_and_symbols_independent():
    out = closed_positions(
        [
            f("buy", 1, "100", 0),
            f("buy", 1, "100", 0, sym="ETHUSD"),
            f("sell", 1, "110", 1, sym="ETHUSD"),
        ],
        CV,
    )
    assert [p.symbol for p in out] == ["ETHUSD"] and out[0].realized_pnl == D("10")


def test_inverse():
    out = closed_positions(
        [f("buy", 100, "50000", 0, "BTCINV"), f("sell", 100, "62500", 1, "BTCINV")], CV
    )
    assert out[0].realized_pnl == D("0.0004")  # 100 * (1/50000 - 1/62500)
