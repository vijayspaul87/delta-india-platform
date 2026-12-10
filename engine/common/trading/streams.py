"""Redis stream names for the trading pipeline, and the one way to submit an intent."""

from __future__ import annotations

import logging

import asyncpg

from engine.common.bus import RedisBus
from engine.common.trading.audit import audit
from engine.common.trading.intents import IntentRecord, IntentStore
from engine.common.trading.models import OrderIntent

log = logging.getLogger(__name__)

INTENTS = "trade.intents"  # new intents -> Risk agent
APPROVED = "trade.approved"  # approved intents -> Execution agent
CONTROL = "trade.control"  # kill switch commands -> Execution agent
OUTCOMES = "trade.outcomes"  # every final decision / result (UI, CLI, alerts)
ALERTS = "alerts"

RISK_GROUP = "risk"
EXECUTION_GROUP = "execution"


async def submit_intent(
    pool: asyncpg.Pool, bus: RedisBus, intent: OrderIntent, *, actor: str
) -> tuple[IntentRecord, bool]:
    """Store the intent (idempotent on idempotency_key) and hand it to the Risk agent.

    A repeated submit returns the original intent and is not published again. If the publish
    fails after the insert, the Risk agent's sweep still picks the intent up from the DB."""
    rec, created = await IntentStore(pool).insert(intent)
    if created:
        await audit(
            pool,
            actor,
            "intent.submit",
            str(intent.id),
            after=intent.model_dump(mode="json"),
        )
        try:
            await bus.publish_json(INTENTS, "intent", {"intent_id": str(intent.id)})
        except Exception:
            log.warning("intent publish failed; risk sweep will pick it up", exc_info=True)
    return rec, created
