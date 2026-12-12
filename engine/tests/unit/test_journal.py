from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.journal import (
    Leg,
    cause,
    duration,
    est_fees,
    excursions,
    group_trades,
    observations,
    pnl,
)

T0 = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


def f(i, side, size, price, mins=0, **kw):
    return {"fill_id": f"f{i}", "order_id": i, "symbol": "BTCUSD", "side": side,
            "size": size, "price": price, "ts": T0 + timedelta(minutes=mins), **kw}  # fmt: skip


def test_groups_open_add_reduce_close_and_flip():
    fills = [
        f(1, "buy", 2, 100),
        f(2, "buy", 1, 103, 1),
        f(3, "sell", 1, 105, 2),
        f(4, "sell", 4, 110, 3),  # closes 2, opens a short of 2
        f(5, "buy", 2, 108, 4),
    ]
    trades = group_trades(fills)
    assert len(trades) == 2
    long, short = trades
    assert [g.kind for g in long.legs] == ["open", "add", "reduce", "close"]
    assert long.closed and long.max_size == 3 and long.key == "f1"
    assert long.entry_price == D(101)  # (2*100 + 1*103)/3
    assert long.exit_price == (D(105) + 2 * D(110)) / 3
    assert pnl(long, D("0.001")) == D("0.001") * 3 * (long.exit_price - D(101))
    assert short.direction == -1 and [g.size for g in short.legs] == [2, 2]
    assert short.legs[0].fill["fill_id"] == "f4" and short.closed


def test_open_trade_has_no_close():
    (t,) = group_trades([f(1, "sell", 1, 100)])
    assert not t.closed and t.closed_at is None and pnl(t, D(1)) is None


def test_fees_and_excursions():
    (t,) = group_trades(
        [f(1, "buy", 10, 100, role="maker"), f(2, "sell", 10, 110, 5, role="taker")]
    )
    assert est_fees(t, D(1), D("0.0002"), D("0.0005")) == D(10) * 100 * D("0.0002") + D(
        10
    ) * 110 * D("0.0005")
    best, worst = excursions(t, [(D(105), D(95)), (D(115), D(104))])
    assert (best, worst) == (D(115), D(95))


def test_causes():
    leg = Leg(f(1, "sell", 1, 100), D(1), "close")
    assert cause(leg, {"stop_order_type": "stop_loss_order", "stop_price": D(99)}, None, None,
                 None)["source"] == "stop_loss"  # fmt: skip
    delivery = {"payload": {"action": "exit_long", "time": "2026-12-12T09:00:00Z"}}
    intent = {"origin": "webhook:tv", "action": "close_position", "params": {}}
    wh = cause(leg, {}, intent, delivery, None)
    assert wh["source"] == "tradingview" and "exit_long" in wh["text"] and "“tv”" in wh["text"]
    liq = Leg(f(2, "sell", 1, 100, reason="liquidation"), D(1), "close")
    assert cause(liq, None, None, None, None)["source"] == "liquidation"
    assert cause(leg, None, None, None, None)["source"] == "external"
    man = cause(leg, {}, {"origin": "manual", "action": "place", "params": {"kind": "market"}},
                None, None)  # fmt: skip
    assert man["text"] == "You placed a market order from the app."
    by_type = cause(leg, {"order_type": "limit_order"}, {"origin": "manual", "action": "place"},
                    None, None)  # fmt: skip
    assert by_type["text"] == "You placed a limit order from the app."
    assert cause(leg, {}, {"origin": "system", "action": "close_all"}, None, None)["source"] == (
        "kill_switch"
    )


def test_observations_and_duration():
    obs = observations(direction=1, result=D(-5), best_usd=D(20), worst_usd=D(-8),
                       stop_risk_usd=None, seconds=30, entry_slip_pct=D("0.2"),
                       exit_source="tradingview", fees=D(1))  # fmt: skip
    text = " ".join(obs)
    assert "winner that turned into a loser" in text
    assert "No stop-loss" in text and "under a minute" in text and "0.20% worse" in text
    assert (
        duration(45) == "45s"
        and duration(3 * 3600 + 120) == "3h 2m"
        and duration(3 * 86400) == "3d 0h"
    )
