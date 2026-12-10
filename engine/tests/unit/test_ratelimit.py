import asyncio

import pytest

from engine.common.clock import FakeClock
from engine.common.ratelimit import (
    DELTA_RATE_LIMITS,
    RateLimitConfig,
    WeightedRateLimiter,
    WeightTooLargeError,
)

CFG = RateLimitConfig(
    quota=10,
    window_s=60,
    default_weight=1,
    weights=(("GET", r"/v2/products(/.*)?", 3),),
    verified=True,
)


def test_weight_lookup():
    assert CFG.weight_for("GET", "/v2/products") == 3
    assert CFG.weight_for("GET", "/v2/products/27") == 3
    assert CFG.weight_for("POST", "/v2/products") == 1
    assert CFG.weight_for("GET", "/v2/tickers") == 1


async def test_within_quota_does_not_wait():
    clock = FakeClock()
    lim = WeightedRateLimiter(CFG, clock)
    for _ in range(10):
        await lim.acquire(1)
    assert clock.sleeps == []
    assert lim.used == 10


async def test_waits_until_window_frees():
    clock = FakeClock()
    lim = WeightedRateLimiter(CFG, clock)
    await lim.acquire(6)
    clock.advance(10)
    await lim.acquire(4)
    await lim.acquire(5)  # must wait for the first 6 to expire at t=60
    assert clock.monotonic() == pytest.approx(60)
    assert lim.used == 9


async def test_block_for_429():
    clock = FakeClock()
    lim = WeightedRateLimiter(CFG, clock)
    lim.block_for(5)
    await lim.acquire(1)
    assert clock.monotonic() == pytest.approx(5)


async def test_oversized_weight_rejected():
    with pytest.raises(WeightTooLargeError):
        await WeightedRateLimiter(CFG, FakeClock()).acquire(11)


async def test_concurrent_acquires_never_exceed_quota():
    clock = FakeClock()
    lim = WeightedRateLimiter(CFG, clock)
    await asyncio.gather(*(lim.acquire(2) for _ in range(20)))
    assert lim.used <= CFG.quota


def test_delta_weights_match_docs():
    w = DELTA_RATE_LIMITS.weight_for
    assert DELTA_RATE_LIMITS.verified is True
    assert DELTA_RATE_LIMITS.quota <= 20_000
    assert w("GET", "/v2/products") == 3
    assert w("GET", "/v2/tickers/BTCUSD") == 3
    assert w("GET", "/v2/history/candles") == 3
    assert w("GET", "/v2/orders") == 3
    assert w("GET", "/v2/positions/margined") == 3
    assert w("GET", "/v2/wallet/balances") == 3
    assert w("POST", "/v2/orders") == 5
    assert w("DELETE", "/v2/orders") == 5
    assert w("POST", "/v2/orders/bracket") == 5
    assert w("GET", "/v2/orders/history") == 10
    assert w("GET", "/v2/fills") == 10
    assert w("POST", "/v2/orders/batch") == 25
    assert w("GET", "/v2/assets") == 1
