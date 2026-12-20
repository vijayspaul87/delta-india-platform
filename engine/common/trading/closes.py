"""A close that failed is sent again.

A strategy or the autopilot asks for a close once (one idempotency key). When Risk or Delta
refuses it (a stale mark, a Delta error), the position would stay open with nobody asking
again. `retry_failed_close` is called on every pass while the position is still there: it
re-sends the close under a new key, up to MAX_RETRIES times RETRY_S apart, then raises a
critical alert (repeated every half hour by the alert agent) until the position is gone.
Nothing is kept in memory: the attempts are read from the intents table, so a restart goes on
where it was. Closes go Risk -> Execution like every order.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import asyncpg

from engine.common.bus import RedisBus
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.streams import ALERTS, submit_intent

MAX_RETRIES = 3
RETRY_S = 10.0


async def retry_failed_close(
    pool: asyncpg.Pool,
    bus: RedisBus,
    *,
    origin: str,
    actor: str,
    symbol: str,
    key: str,
    who: str,
    now: datetime | None = None,
    **params: Any,
) -> str:
    """`key`: the idempotency key of the first close. Returns what happened:
    "wait" (still under way, or too soon), "retried", "gave_up" (alerted)."""
    now = now or datetime.now(UTC)
    keys = [key] + [f"{key}:r{i}" for i in range(1, MAX_RETRIES + 1)]
    rows = await pool.fetch(
        "SELECT idempotency_key, status, updated_at, reject_reason, error FROM order_intents"
        " WHERE idempotency_key = ANY($1::text[])",
        keys,
    )
    by_key = {r["idempotency_key"]: r for r in rows}
    n = max((i for i, k in enumerate(keys) if k in by_key), default=-1)
    if n < 0:
        return "wait"
    last = by_key[keys[n]]
    if last["status"] not in ("rejected", "failed"):
        return "wait"
    why = str(last["reject_reason"] or last["error"] or "refused")[:300]
    if n >= MAX_RETRIES:
        await bus.publish_json(
            ALERTS,
            "close.failed",
            {"severity": "critical", "agent": who, "symbol": symbol,
             "title": f"CLOSE FAILED {symbol}: still open after {MAX_RETRIES + 1} tries",
             "note": f"{who}: close it by hand. Last answer: {why}"},
        )  # fmt: skip
        return "gave_up"
    if (now - last["updated_at"]).total_seconds() < RETRY_S:
        return "wait"
    intent = OrderIntent.create(
        origin, Action.CLOSE_POSITION, symbol, idempotency_key=keys[n + 1][:128], **params
    )
    await submit_intent(pool, bus, intent, actor=actor)
    return "retried"
