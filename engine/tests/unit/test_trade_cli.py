from decimal import Decimal

import pytest
from pydantic import ValidationError

from engine.common.trading.models import Action
from engine.scripts.trade import build_parser, intent_from_args


def intent(*argv):
    return intent_from_args(build_parser().parse_args(list(argv)))


def test_limit_and_market():
    i = intent("place", "BTCUSD", "buy", "2", "--limit", "49000", "--post-only")
    assert i.action is Action.PLACE and i.params["kind"] == "limit"
    assert i.params["post_only"] is True and i.params["limit_price"] == "49000"
    m = intent("place", "BTCUSD", "sell", "1", "--market", "--reduce-only", "--ioc")
    assert m.params["kind"] == "market" and m.params["reduce_only"] is True
    assert m.params["time_in_force"] == "ioc"


def test_stop_and_take_profit_and_bracket():
    assert intent("place", "BTCUSD", "buy", "1", "--stop", "51000").params["kind"] == (
        "stop_market"
    )
    sl = intent("place", "BTCUSD", "buy", "1", "--stop", "51000", "--limit", "51050")
    assert sl.params["kind"] == "stop_limit" and sl.params["stop_price"] == "51000"
    tp = intent("place", "BTCUSD", "sell", "1", "--take-profit", "55000")
    assert tp.params["kind"] == "take_profit_market"
    br = intent("place", "BTCUSD", "buy", "1", "--limit", "49000", "--sl", "47000", "--tp", "53000")
    assert br.params["bracket_stop_loss_price"] == "47000"
    assert br.params["bracket_take_profit_price"] == "53000"


def test_other_actions():
    assert intent("modify", "BTCUSD", "5", "--price", "1").params == {
        "order_id": 5, "limit_price": "1",
    }  # fmt: skip
    assert intent("cancel", "BTCUSD", "123").params == {"order_id": 123}
    assert intent("cancel", "BTCUSD", "abcdef").params == {"client_order_id": "abcdef"}
    assert intent("cancel-all").symbol is None
    assert intent("close", "BTCUSD", "--percent", "25").params["percent"] == "25"
    assert intent("close-all").action is Action.CLOSE_ALL
    assert Decimal(intent("leverage", "BTCUSD", "5").params["leverage"]) == 5
    assert intent("--key", "k1", "close-all").idempotency_key == "k1"


def test_invalid_rejected_locally():
    with pytest.raises(ValidationError):
        intent("place", "BTCUSD", "buy", "1")  # limit order without --limit
    with pytest.raises(ValidationError):
        intent("modify", "BTCUSD", "5")  # nothing to change
