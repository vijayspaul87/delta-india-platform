"""Integration fixtures. Need a real Postgres and Redis:

    DELTA_TEST_PG_DSN=postgresql://user@host:port/postgres
    DELTA_TEST_REDIS_URL=redis://host:port/15

Each test gets a fresh, throwaway database. Tests skip if the variables are unset.
"""

import os
import uuid

import asyncpg
import pytest

from engine.common.bus import RedisBus
from engine.common.db import connect_pool, migrate

PG_DSN = os.environ.get("DELTA_TEST_PG_DSN")
REDIS_URL = os.environ.get("DELTA_TEST_REDIS_URL")


def _dsn_with_db(dsn: str, db: str) -> str:
    base, _, _ = dsn.rpartition("/")
    return f"{base}/{db}"


async def bots_on(pool):
    """Switch the bots stopped by migration 0078 back on: the tests of what they do need them."""
    await pool.execute(
        "UPDATE strategies SET paused = false WHERE updated_by = 'owner: fewer bots'"
    )
    await pool.execute("UPDATE autopilot_books SET mode = 'paper', updated_by = 'migration'")
    await pool.execute("UPDATE bot_config SET mode = 'paper'")


@pytest.fixture
async def pg_pool(request):
    """A migrated database with every bot on; `@pytest.mark.as_shipped` keeps the real defaults."""
    if not PG_DSN:
        pytest.skip("DELTA_TEST_PG_DSN not set")
    name = f"delta_it_{uuid.uuid4().hex[:10]}"
    admin = await asyncpg.connect(PG_DSN)
    await admin.execute(f'CREATE DATABASE "{name}"')
    pool = await connect_pool(_dsn_with_db(PG_DSN, name))
    try:
        await migrate(pool)
        if not request.node.get_closest_marker("as_shipped"):
            await bots_on(pool)
        yield pool
    finally:
        await pool.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


@pytest.fixture
async def bus():
    if not REDIS_URL:
        pytest.skip("DELTA_TEST_REDIS_URL not set")
    b = RedisBus.from_url(REDIS_URL, prefix=f"it{uuid.uuid4().hex[:8]}:")
    try:
        yield b
    finally:
        keys = await b.redis.keys(b.prefix + "*")
        if keys:
            await b.redis.delete(*keys)
        await b.aclose()
