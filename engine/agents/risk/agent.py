"""Risk agent (PLAN.md §4.4): every order intent, bot or manual, is checked here first.

Consumes trade.intents (consumer group, at-least-once), evaluates each pending intent
against limits and current state, records approve/reject with every check's result, and
forwards approved intents to trade.approved. Holds no API keys and never talks to Delta's
trading endpoints. Run a single instance: decisions are serialized so that two intents
cannot both squeeze under the same limit.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import asyncpg

from engine.common.bus import RedisBus
from engine.common.delta.client import DeltaClient
from engine.common.products import ProductCache
from engine.common.trading.audit import audit
from engine.common.trading.intents import IntentRecord, IntentStore
from engine.common.trading.models import Status
from engine.common.trading.risk import evaluate
from engine.common.trading.state import load_risk_context
from engine.common.trading.streams import APPROVED, INTENTS, OUTCOMES, RISK_GROUP

log = logging.getLogger(__name__)
AGENT = "risk"


class RiskAgent:
    def __init__(
        self,
        pool: asyncpg.Pool,
        bus: RedisBus,
        rest: DeltaClient | None,
        *,
        products: ProductCache | None = None,
        consumer: str = "risk-1",
        sweep_interval_s: float = 5.0,
        sweep_min_age_s: float = 3.0,
        product_refresh_s: float = 3600.0,
        health_interval_s: float = 5.0,
    ) -> None:
        self.pool = pool
        self.bus = bus
        self.rest = rest
        self.products = products or ProductCache()
        self.intents = IntentStore(pool)
        self.consumer = consumer
        self.sweep_interval_s = sweep_interval_s
        self.sweep_min_age_s = sweep_min_age_s
        self.product_refresh_s = product_refresh_s
        self.health_interval_s = health_interval_s
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self.stats = {"approved": 0, "rejected": 0, "errors": 0}
        self._last_loop = time.monotonic()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        if self.rest is not None and not len(self.products):
            await self.products.refresh(self.rest)
        await self.bus.ensure_group(INTENTS, RISK_GROUP)
        tasks = [
            asyncio.create_task(self._consume(), name="risk_consume"),
            asyncio.create_task(self._every(self.sweep_interval_s, self.sweep)),
            asyncio.create_task(self._every(self.health_interval_s, self._health)),
        ]
        if self.rest is not None:
            tasks.append(
                asyncio.create_task(self._every(self.product_refresh_s, self._refresh_products))
            )
        log.info("risk agent started")
        await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        log.info("risk agent stopped")

    async def _consume(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                entries = await self.bus.read_group(
                    RISK_GROUP, self.consumer, [INTENTS], block_ms=1000
                )
                for stream, entry_id, _kind, data in entries:
                    await self.handle(uuid.UUID(str(data["intent_id"])))
                    await self.bus.ack(stream, RISK_GROUP, entry_id)
                self._last_loop = time.monotonic()
                backoff = 0.5
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("risk consume loop error; retrying")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10)

    async def sweep(self) -> None:
        """Pick up intents whose stream message was lost (publish failed, Redis restarted)."""
        now = datetime.now(UTC)
        for rec in await self.intents.in_status(Status.PENDING_RISK):
            if (now - rec.created_at).total_seconds() >= self.sweep_min_age_s:
                await self.handle(rec.intent.id)

    async def handle(self, intent_id: uuid.UUID) -> Status | None:
        async with self._lock:
            rec = await self.intents.get(intent_id)
            if rec is None:
                log.warning("unknown intent", extra={"intent_id": str(intent_id)})
                return None
            if rec.status is not Status.PENDING_RISK:
                return rec.status  # duplicate delivery: already decided
            return await self._decide(rec)

    async def _decide(self, rec: IntentRecord) -> Status:
        intent = rec.intent
        ctx = await load_risk_context(
            self.pool, self.products, intent.symbol, exclude_intent=intent.id
        )
        decision = evaluate(intent, ctx)
        to = Status.APPROVED if decision.approved else Status.REJECTED
        ok = await self.intents.transition(
            intent.id,
            Status.PENDING_RISK,
            to,
            reject_reason=decision.reason if not decision.approved else None,
            risk_checks=decision.checks_json(),
        )
        if not ok:  # someone else decided it (should not happen with one Risk agent)
            cur = await self.intents.get(intent.id)
            return cur.status if cur else to
        await audit(
            self.pool,
            AGENT,
            "risk.approve" if decision.approved else "risk.reject",
            str(intent.id),
            details={"reason": decision.reason, "checks": decision.checks_json()},
        )
        if decision.approved:
            self.stats["approved"] += 1
            await self.bus.publish_json(APPROVED, "intent", {"intent_id": str(intent.id)})
        else:
            self.stats["rejected"] += 1
            log.info(
                "intent rejected",
                extra={"intent_id": str(intent.id), "reason": decision.reason},
            )
            await self.bus.publish_json(
                OUTCOMES,
                "intent",
                {"intent_id": str(intent.id), "status": to.value, "reason": decision.reason},
            )
        return to

    async def _refresh_products(self) -> None:
        assert self.rest is not None
        await self.products.refresh(self.rest)

    async def _health(self) -> None:
        h: dict[str, Any] = {
            "agent": AGENT,
            "ts": time.time(),
            "products": len(self.products),
            "loop_age_s": round(time.monotonic() - self._last_loop, 1),
            **self.stats,
        }
        await self.bus.heartbeat(AGENT, h, ttl_s=max(15, int(self.health_interval_s * 3)))

    async def _every(self, interval_s: float, fn: Any) -> None:
        while not self._stop.is_set():
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("periodic task failed", extra={"task": fn.__name__})
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval_s)
            except TimeoutError:
                pass
