"""Shared state, request context and guards for the control API."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import asyncpg
from fastapi import Depends, HTTPException, Request, WebSocket

from api.auth import AuthStore, Session
from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.products import ProductCache
from engine.common.trading.audit import audit

SESSION_COOKIE = "sid"
REFRESH_COOKIE = "rt"
DEVICE_COOKIE = "did"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass
class AppState:
    settings: Settings
    pool: asyncpg.Pool
    bus: RedisBus
    auth: AuthStore
    products: ProductCache
    github: Any = None  # deploy flow client (engine/jarvis/codeflow.py); None = not set up

    async def refresh_products(self) -> None:
        rows = await self.pool.fetch("SELECT raw FROM products")
        self.products.load([jload(r["raw"]) for r in rows])


def jload(v: Any) -> Any:
    """JSONB columns arrive as text (no codec on the shared pool): decode for the client."""
    if isinstance(v, str | bytes):
        try:
            return jsonx.loads(v)
        except jsonx.JSONDecodeError:
            return v
    return v


def state(request: Request) -> AppState:
    st: AppState = request.app.state.core
    return st


def client_ip(request: Request | WebSocket, settings: Settings) -> str:
    if settings.api_trust_cf_ip_header:
        cf = request.headers.get("cf-connecting-ip")
        if cf:
            return cf
    return request.client.host if request.client else "unknown"


@dataclass
class Ctx:
    """Authenticated request context."""

    st: AppState
    session: Session
    ip: str
    user_agent: str
    idempotency_key: str | None

    @property
    def actor(self) -> str:
        return f"user:{self.session.user.username}"

    async def audit(self, action: str, target: str | None = None, **details: Any) -> None:
        await audit(
            self.st.pool,
            self.actor,
            action,
            target,
            details={
                "ip": self.ip,
                "device_id": self.session.device_id,
                "user_agent": self.user_agent[:200],
                **details,
            },
        )

    def require_stepup(self, what: str) -> None:
        if not self.session.stepped_up(self.st.settings.api_stepup_min):
            raise HTTPException(
                403,
                {
                    "error": "step_up_required",
                    "detail": f"{what} needs a fresh TOTP or passkey check: POST /auth/step-up",
                },
            )


async def ctx(request: Request, st: AppState = Depends(state)) -> Ctx:  # noqa: B008
    session = await st.auth.get_session(request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise HTTPException(401, {"error": "not_authenticated"})
    key = request.headers.get("idempotency-key")
    if request.method in MUTATING:
        origin = request.headers.get("origin")
        if origin is not None and origin != st.settings.api_origin:
            raise HTTPException(403, {"error": "bad_origin"})
        # A custom header cannot be sent cross-site without a CORS preflight, which this API
        # never grants: together with SameSite=Strict cookies this blocks CSRF.
        if not key or len(key) > 100:
            raise HTTPException(
                400,
                {
                    "error": "idempotency_key_required",
                    "detail": "send an Idempotency-Key header (any unique "
                    "string, e.g. a UUID) with every change",
                },
            )
    return Ctx(
        st, session, client_ip(request, st.settings), request.headers.get("user-agent", ""), key
    )


async def rate_limit_orders(c: Ctx) -> None:
    """Per-user limit on order actions (PLAN.md §6: e.g. 10/min)."""
    import time

    minute = int(time.time() // 60)
    k = f"rl:orders:{c.session.user.id}:{minute}"
    n = await c.st.bus.redis.incr(c.st.bus.prefix + k)
    if n == 1:
        await c.st.bus.redis.expire(c.st.bus.prefix + k, 120)
    if n > c.st.settings.api_order_rate_per_min:
        raise HTTPException(
            429,
            {
                "error": "rate_limited",
                "detail": f"max {c.st.settings.api_order_rate_per_min} order actions per minute",
            },
        )


def new_idempotency() -> str:
    return str(uuid.uuid4())
