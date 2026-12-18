"""Append-only audit log (UPDATE/DELETE/TRUNCATE are refused by a DB trigger)."""

from __future__ import annotations

from typing import Any

import asyncpg

from engine.common import jsonx

_SQL = (
    "INSERT INTO audit_log (actor, action, target, before, after, details)"
    " VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb) RETURNING id"
)


def _j(v: Any) -> str | None:
    return None if v is None else jsonx.dumps(v, default=str).decode()


async def audit(
    conn: asyncpg.Connection | asyncpg.Pool,
    actor: str,
    action: str,
    target: str | None = None,
    *,
    before: Any = None,
    after: Any = None,
    details: Any = None,
) -> int:
    row_id: int = await conn.fetchval(
        _SQL, actor, action, target, _j(before), _j(after), _j(details)
    )
    return row_id
