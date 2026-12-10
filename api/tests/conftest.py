"""API test fixtures: the real app on a throwaway DB + Redis prefix, via httpx ASGI."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pyotp
import pytest

from api.app import create_app
from api.auth import AuthStore
from engine.common.config import Settings
from engine.tests.integration.conftest import bus, pg_pool  # noqa: F401 - fixtures

ORIGIN = "https://localhost"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        api_origin=ORIGIN,
        api_rp_id="localhost",
        api_cookie_secure=True,
        api_stepup_order_notional=2000.0,
    )


class Api:
    """Test client helper: holds cookies, adds Idempotency-Key and Origin to changes."""

    def __init__(self, client: httpx.AsyncClient, pool: Any, settings: Settings) -> None:
        self.c = client
        self.pool = pool
        self.settings = settings
        self.secret: str | None = None
        self.username: str | None = None

    async def req(
        self, method: str, path: str, *, key: str | None = None, **kw: Any
    ) -> httpx.Response:
        headers = kw.pop("headers", {})
        headers.setdefault("origin", ORIGIN)
        if method != "GET":
            headers.setdefault("idempotency-key", key or str(uuid.uuid4()))
        return await self.c.request(method, path, headers=headers, **kw)

    async def code(self) -> str:
        """A TOTP code that has not been used yet (tests run faster than 30 s steps)."""
        await self.pool.execute("UPDATE users SET totp_last_step = 0")
        assert self.secret
        return pyotp.TOTP(self.secret).at(time.time())

    async def create_user(self, name: str = "vijay") -> None:
        _, self.secret = await AuthStore(self.pool, self.settings).create_user(name)
        self.username = name

    async def login(self) -> httpx.Response:
        r = await self.req(
            "POST", "/auth/login/totp", json={"username": self.username, "code": await self.code()}
        )
        assert r.status_code == 200, r.text
        return r

    async def step_up(self) -> None:
        r = await self.req("POST", "/auth/step-up", json={"code": await self.code()})
        assert r.status_code == 200, r.text

    async def expire_stepup(self) -> None:
        await self.pool.execute("UPDATE sessions SET stepup_at = now() - interval '1 hour'")


@pytest.fixture
async def api(pg_pool, bus, settings) -> AsyncIterator[Api]:  # noqa: F811
    app = create_app(settings, pool=pg_pool, bus=bus)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
            a = Api(client, pg_pool, settings)
            a.app = app  # type: ignore[attr-defined]
            yield a
