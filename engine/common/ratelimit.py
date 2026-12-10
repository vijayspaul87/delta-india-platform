"""Weighted sliding-window rate limiter.

Every REST call costs a weight; the sum of weights in the trailing window must stay under
the quota. Callers `await limiter.acquire(weight)`, which waits until budget is available.

!! The quota, window and per-endpoint weights below are NOT VERIFIED against
!! docs.delta.exchange (the docs host was unreachable when Phase 1 was written).
!! They are deliberately conservative placeholders. Confirm and update
!! DELTA_RATE_LIMITS before Phase 3 (order flow). See CHANGELOG.md.

Phase 1 is in-process. Phase 3 needs it shared across agents (Redis-backed, same interface).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from dataclasses import dataclass, field

from engine.common.clock import Clock, SystemClock

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimitConfig:
    quota: int
    window_s: float
    default_weight: int
    # (METHOD or "*", path regex) -> weight; first match wins
    weights: tuple[tuple[str, str, int], ...] = field(default_factory=tuple)
    verified: bool = False

    def weight_for(self, method: str, path: str) -> int:
        for m, pattern, w in self.weights:
            if (m == "*" or m == method.upper()) and re.fullmatch(pattern, path):
                return w
        return self.default_weight


# UNVERIFIED placeholders (see module docstring). Kept well below any plausible exchange limit.
DELTA_RATE_LIMITS = RateLimitConfig(
    quota=2000,
    window_s=300.0,
    default_weight=10,
    weights=(
        ("GET", r"/v2/products(/.*)?", 3),
        ("GET", r"/v2/tickers(/.*)?", 3),
        ("GET", r"/v2/l2orderbook/.+", 3),
        ("GET", r"/v2/wallet/balances", 3),
        ("GET", r"/v2/history/candles", 3),
    ),
    verified=False,
)


class WeightTooLargeError(ValueError):
    pass


class WeightedRateLimiter:
    def __init__(self, config: RateLimitConfig, clock: Clock | None = None) -> None:
        self.config = config
        self._clock = clock or SystemClock()
        self._events: deque[tuple[float, int]] = deque()
        self._used = 0
        self._blocked_until = 0.0
        self._lock = asyncio.Lock()
        if not config.verified:
            log.warning("rate limit config is UNVERIFIED against Delta docs; using placeholders")

    @property
    def used(self) -> int:
        self._evict(self._clock.monotonic())
        return self._used

    def _evict(self, now: float) -> None:
        cutoff = now - self.config.window_s
        while self._events and self._events[0][0] <= cutoff:
            _, w = self._events.popleft()
            self._used -= w

    def block_for(self, seconds: float) -> None:
        """Exchange said slow down (HTTP 429): stop all calls for `seconds`."""
        self._blocked_until = max(self._blocked_until, self._clock.monotonic() + seconds)

    async def acquire(self, weight: int) -> None:
        if weight > self.config.quota:
            raise WeightTooLargeError(f"weight {weight} exceeds quota {self.config.quota}")
        async with self._lock:  # FIFO fairness: one waiter at a time
            while True:
                now = self._clock.monotonic()
                if now < self._blocked_until:
                    await self._clock.sleep(self._blocked_until - now)
                    continue
                self._evict(now)
                if self._used + weight <= self.config.quota:
                    self._events.append((now, weight))
                    self._used += weight
                    return
                oldest_ts = self._events[0][0]
                await self._clock.sleep(max(oldest_ts + self.config.window_s - now, 0.001))
