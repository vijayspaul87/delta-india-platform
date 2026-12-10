"""Live testnet checks (Phase 1 acceptance). Opt-in:

    DELTA_RUN_TESTNET=1 uv run pytest -m testnet
"""

import os

import pytest

from engine.common.config import Settings
from engine.common.delta import DeltaClient
from engine.common.products import ProductCache
from engine.common.secrets import KeyKind, load_delta_credentials

pytestmark = [
    pytest.mark.testnet,
    pytest.mark.skipif(os.environ.get("DELTA_RUN_TESTNET") != "1", reason="DELTA_RUN_TESTNET!=1"),
]


@pytest.fixture
def settings():
    s = Settings()
    assert s.delta_env.value == "testnet"
    return s


async def test_products_and_tickers(settings):
    async with DeltaClient.from_settings(settings) as c:
        cache = ProductCache()
        await cache.refresh(c)
        assert len(cache) > 0
        assert len(await c.get_tickers()) > 0


async def test_wallet(settings):
    creds = load_delta_credentials(settings, KeyKind.READ)
    async with DeltaClient.from_settings(settings, creds) as c:
        assert isinstance(await c.get_wallet_balances(), list)
