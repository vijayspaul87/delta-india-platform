"""Postgres connection and schema migrations.

Migrations are plain SQL files in engine/db/migrations, applied in filename order, each in
its own transaction, and recorded in schema_migrations. Re-running is a no-op.
"""

from __future__ import annotations

import logging
from pathlib import Path

import asyncpg

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"


async def connect_pool(dsn: str, *, min_size: int = 1, max_size: int = 5) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
    assert pool is not None
    return pool


async def migrate(pool: asyncpg.Pool, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    applied_now: list[str] = []
    async with pool.acquire() as conn:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        # Serialize concurrent migrators (several agents may start at once).
        await conn.execute("SELECT pg_advisory_lock(744117)")
        try:
            done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
            files = sorted(migrations_dir.glob("*.sql"))  # noqa: ASYNC240 - startup only
            for path in files:
                if path.name in done:
                    continue
                async with conn.transaction():
                    await conn.execute(path.read_text())
                    await conn.execute(
                        "INSERT INTO schema_migrations (version) VALUES ($1)", path.name
                    )
                applied_now.append(path.name)
                log.info("migration applied", extra={"version": path.name})
        finally:
            await conn.execute("SELECT pg_advisory_unlock(744117)")
    return applied_now
