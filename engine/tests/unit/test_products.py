from decimal import Decimal

import httpx
import pytest
import respx

from engine.common.delta import DeltaClient
from engine.common.products import ProductCache, UnknownProductError

RAW = [
    {
        "id": 27,
        "symbol": "BTCUSD",
        "contract_type": "perpetual_futures",
        "state": "live",
        "tick_size": "0.5",
        "contract_value": "0.001",
        "extra_field": 1,
    },
    {
        "id": 3136,
        "symbol": "ETHUSD",
        "contract_type": "perpetual_futures",
        "state": "live",
        "tick_size": "0.05",
        "contract_value": "0.01",
    },
    {"symbol": "BROKEN"},  # missing id
]


def test_load_and_lookup():
    c = ProductCache()
    c.load(RAW)
    assert len(c) == 2
    assert c.by_id(27).symbol == "BTCUSD"
    assert c.by_symbol("ETHUSD").id == 3136
    assert c.by_symbol("BTCUSD").tick_size == Decimal("0.5")
    assert c.symbols() == ["BTCUSD", "ETHUSD"]
    with pytest.raises(UnknownProductError):
        c.by_symbol("NOPE")
    with pytest.raises(UnknownProductError):
        c.by_id(1)


def test_round_price():
    c = ProductCache()
    c.load(RAW)
    assert c.round_price("BTCUSD", Decimal("100.26")) == Decimal("100.5")
    assert c.round_price("BTCUSD", Decimal("100.24")) == Decimal("100.0")
    assert c.round_price("BTCUSD", Decimal("100.9"), "down") == Decimal("100.5")
    assert c.round_price("ETHUSD", Decimal("2000.01"), "up") == Decimal("2000.05")


def test_reload_replaces_atomically():
    c = ProductCache()
    c.load(RAW)
    c.load([RAW[1]])
    assert c.symbols() == ["ETHUSD"]


@respx.mock
async def test_refresh_from_client():
    respx.get("https://x/v2/products").mock(
        return_value=httpx.Response(200, json={"success": True, "result": RAW[:2]})
    )
    c = ProductCache()
    async with DeltaClient("https://x") as client:
        await c.refresh(client)
    assert len(c) == 2
