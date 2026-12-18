"""Persistence for order intents, with idempotency and single-winner status transitions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import asyncpg

from engine.common import jsonx
from engine.common.trading.models import Action, OrderIntent, Status

# Full literal queries (no string building) so the SQL is fixed at import time.
_SELECT = (
    "SELECT id, idempotency_key, client_order_id, origin, action, symbol, params, status,"
    " reject_reason, risk_checks, result, error, created_at, updated_at FROM order_intents"
)
_INSERT = (
    "INSERT INTO order_intents (id, idempotency_key, client_order_id, origin, action,"
    " symbol, params, status) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8)"
    " ON CONFLICT (idempotency_key) DO NOTHING"
    " RETURNING id, idempotency_key, client_order_id, origin, action, symbol, params, status,"
    " reject_reason, risk_checks, result, error, created_at, updated_at"
)
_BY_KEY = _SELECT + " WHERE idempotency_key = $1"
_BY_ID = _SELECT + " WHERE id = $1"
_BY_COID = _SELECT + " WHERE client_order_id = $1"
_IN_STATUS = _SELECT + " WHERE status = ANY($1::text[]) ORDER BY created_at LIMIT $2"


def _j(v: Any) -> str | None:
    return None if v is None else jsonx.dumps(v, default=str).decode()


def _load(v: Any) -> Any:
    return jsonx.loads(v) if isinstance(v, str) else v


@dataclass(frozen=True, slots=True)
class IntentRecord:
    intent: OrderIntent
    status: Status
    reject_reason: str | None
    risk_checks: Any
    result: Any
    error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, r: asyncpg.Record) -> IntentRecord:
        intent = OrderIntent(
            id=r["id"],
            origin=r["origin"],
            action=Action(r["action"]),
            symbol=r["symbol"],
            params=_load(r["params"]),
            idempotency_key=r["idempotency_key"],
            client_order_id=r["client_order_id"],
        )
        return cls(
            intent=intent,
            status=Status(r["status"]),
            reject_reason=r["reject_reason"],
            risk_checks=_load(r["risk_checks"]),
            result=_load(r["result"]),
            error=r["error"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def summary(self) -> dict[str, Any]:
        return {
            "intent_id": str(self.intent.id),
            "action": self.intent.action.value,
            "symbol": self.intent.symbol,
            "status": self.status.value,
            "reject_reason": self.reject_reason,
            "result": self.result,
            "error": self.error,
        }


class IntentStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def insert(self, intent: OrderIntent) -> tuple[IntentRecord, bool]:
        """Insert a new intent. If its idempotency_key was already used, return the existing
        intent and created=False instead (a double-submit is one order)."""
        row = await self.pool.fetchrow(
            _INSERT,
            intent.id,
            intent.idempotency_key,
            intent.client_order_id,
            intent.origin,
            intent.action.value,
            intent.symbol,
            _j(intent.params),
            Status.PENDING_RISK.value,
        )
        if row is not None:
            return IntentRecord.from_row(row), True
        existing = await self.pool.fetchrow(
            _BY_KEY,
            intent.idempotency_key,
        )
        assert existing is not None
        return IntentRecord.from_row(existing), False

    async def get(self, intent_id: uuid.UUID) -> IntentRecord | None:
        row = await self.pool.fetchrow(_BY_ID, intent_id)
        return None if row is None else IntentRecord.from_row(row)

    async def by_client_order_id(self, coid: str) -> IntentRecord | None:
        row = await self.pool.fetchrow(_BY_COID, coid)
        return None if row is None else IntentRecord.from_row(row)

    async def transition(
        self,
        intent_id: uuid.UUID,
        from_status: Status | tuple[Status, ...],
        to: Status,
        *,
        reject_reason: str | None = None,
        risk_checks: Any = None,
        result: Any = None,
        error: str | None = None,
    ) -> bool:
        """Move intent to `to` only if it is currently in `from_status`. Returns False if some
        other worker got there first (or the intent is in another state)."""
        froms = (from_status,) if isinstance(from_status, Status) else from_status
        status = await self.pool.fetchval(
            "UPDATE order_intents SET status = $3,"
            " reject_reason = COALESCE($4, reject_reason),"
            " risk_checks = COALESCE($5::jsonb, risk_checks),"
            " result = COALESCE($6::jsonb, result),"
            " error = COALESCE($7, error), updated_at = now()"
            " WHERE id = $1 AND status = ANY($2::text[]) RETURNING status",
            intent_id,
            [f.value for f in froms],
            to.value,
            reject_reason,
            _j(risk_checks),
            _j(result),
            error,
        )
        return status is not None

    async def in_status(self, *statuses: Status, limit: int = 100) -> list[IntentRecord]:
        rows = await self.pool.fetch(
            _IN_STATUS,
            [s.value for s in statuses],
            limit,
        )
        return [IntentRecord.from_row(r) for r in rows]

    async def count_since(self, since: datetime, origin: str | None = None) -> int:
        """Intents that reached Risk approval since `since` (for the order-rate limit)."""
        n: int = await self.pool.fetchval(
            "SELECT count(*) FROM order_intents WHERE created_at >= $1"
            " AND status NOT IN ('rejected', 'pending_risk')"
            " AND action IN ('place', 'modify')"
            " AND ($2::text IS NULL OR origin = $2)",
            since,
            origin,
        )
        return n
