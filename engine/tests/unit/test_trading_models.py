from decimal import Decimal

import pytest
from pydantic import ValidationError

from engine.common.products import Product
from engine.common.trading.models import Action, ModifyParams, OrderIntent, PlaceParams, Side
from engine.common.trading.orders import (
    CannotSplit,
    close_body,
    edit_body,
    notional_usd,
    place_body,
    split_refusal,
)

BTC = Product.model_validate(
    {"id": 84, "symbol": "BTCUSD", "tick_size": "0.1", "contract_value": "0.001",
     "notional_type": "vanilla"}
)  # fmt: skip
INV = Product.model_validate(
    {"id": 1, "symbol": "INVUSD", "tick_size": "0.5", "contract_value": "1",
     "notional_type": "inverse"}
)  # fmt: skip


def test_place_intent_gets_32_char_client_order_id():
    i = OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="buy", size=2, limit_price=1)
    assert i.client_order_id is not None and len(i.client_order_id) == 32
    assert i.params["kind"] == "limit"


@pytest.mark.parametrize(
    "params",
    [
        {"side": "buy", "size": 0, "limit_price": 1},  # size must be > 0
        {"side": "buy", "size": 1, "kind": "limit"},  # limit needs price
        {"side": "buy", "size": 1, "kind": "market", "limit_price": 1},
        {"side": "buy", "size": 1, "kind": "stop_market"},  # needs stop price
        {"side": "buy", "size": 1, "kind": "market", "post_only": True},
        {"side": "buy", "size": 1, "limit_price": 1, "leverage": 5},  # unknown field
    ],
)
def test_bad_place_params_rejected(params):
    with pytest.raises(ValidationError):
        OrderIntent.create("manual", Action.PLACE, "BTCUSD", **params)


def test_symbol_required():
    with pytest.raises(ValidationError):
        OrderIntent.create("manual", Action.PLACE, None, side="buy", size=1, kind="market")
    OrderIntent.create("manual", Action.CANCEL_ALL)  # no symbol is fine


def test_place_body_limit_rounds_to_tick():
    p = PlaceParams(side=Side.BUY, size=3, limit_price=Decimal("50000.04"), post_only=True)
    b = place_body(p, BTC, "c" * 32)
    assert b == {
        "product_id": 84, "product_symbol": "BTCUSD", "size": 3, "side": "buy",
        "order_type": "limit_order", "time_in_force": "gtc", "post_only": True,
        "reduce_only": False, "client_order_id": "c" * 32, "limit_price": "50000",
    }  # fmt: skip


def test_place_body_stop_limit_with_bracket():
    p = PlaceParams(
        side=Side.SELL, size=1, kind="stop_limit", stop_price=Decimal("49000"),
        limit_price=Decimal("48900.07"), bracket_take_profit_price=Decimal("45000"),
    )  # fmt: skip
    b = place_body(p, BTC, "x")
    assert b["order_type"] == "limit_order"
    assert b["stop_order_type"] == "stop_loss_order"
    assert b["stop_price"] == "49000"
    assert b["limit_price"] == "48900.1"
    assert b["bracket_take_profit_price"] == "45000"


def test_take_profit_market():
    p = PlaceParams(side=Side.SELL, size=1, kind="take_profit_market", stop_price=Decimal(1))
    b = place_body(p, BTC, "x")
    assert (b["order_type"], b["stop_order_type"]) == ("market_order", "take_profit_order")
    assert "limit_price" not in b


def test_edit_body_keeps_size_when_unchanged():
    b = edit_body(ModifyParams(order_id=9, limit_price=Decimal("100.06")), BTC, current_size=4)
    assert b == {"id": 9, "product_id": 84, "product_symbol": "BTCUSD", "size": 4,
                 "limit_price": "100.1"}  # fmt: skip


def test_close_body():
    b = close_body(-7, BTC, Decimal(50), "c")
    assert (b["side"], b["size"], b["reduce_only"], b["order_type"]) == (
        "buy", 3, True, "market_order",
    )  # fmt: skip
    assert close_body(5, BTC, Decimal(10), "c")["size"] == 1  # at least one contract
    # a partial close that would close everything (50 % of 1) is refused, not sent as Close
    with pytest.raises(CannotSplit, match="whole position"):
        close_body(1, BTC, Decimal(50), "c")
    assert split_refusal(-1, Decimal(50)) and split_refusal(1, Decimal(10))
    assert split_refusal(2, Decimal(90)) is None  # 1 of 2
    assert split_refusal(2, Decimal(50)) is None and split_refusal(1, Decimal(100)) is None
    assert close_body(5, BTC, Decimal(100), "c")["side"] == "sell"
    with pytest.raises(ValueError):
        close_body(0, BTC, Decimal(100), "c")


def test_notional():
    assert notional_usd(BTC, 10, Decimal(50000)) == Decimal(500)
    assert notional_usd(BTC, -10, Decimal(50000)) == Decimal(500)
    assert notional_usd(INV, 100, Decimal(50000)) == Decimal(100)
