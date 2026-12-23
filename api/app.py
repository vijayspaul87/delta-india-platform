"""Control API application factory (PLAN.md §6)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.auth import AuthStore
from api.deps import AppState
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.db import connect_pool, migrate
from engine.common.products import ProductCache
from engine.jarvis import codeflow

log = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=(self)",  # voice (Jarvis)
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"
PAGE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)


async def watch_code_changes(core: AppState) -> None:
    """Jarvis's deploy flow: follow changes on GitHub and the deployer (codeflow.tick)."""
    from api.routes.deploy import queue_deploy

    while True:
        try:
            await codeflow.tick(core.pool, core.bus, core.github, queue_deploy)
        except Exception:
            log.exception("code change watcher")
        await asyncio.sleep(core.settings.jarvis_code_poll_s)


def create_app(
    settings: Settings,
    *,
    pool: Any = None,
    bus: RedisBus | None = None,
) -> FastAPI:
    """Pass pool/bus to share existing connections (tests); otherwise they are created and
    the DB is migrated on startup."""

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own_pool = pool is None
        own_bus = bus is None
        p = pool or await connect_pool(settings.postgres_dsn, max_size=10)
        if own_pool:
            await migrate(p)
        b = bus or RedisBus.from_url(settings.redis_url)
        core = AppState(settings, p, b, AuthStore(p, settings), ProductCache())
        await core.refresh_products()
        core.github = codeflow.github(settings)
        app.state.core = core
        watcher = asyncio.create_task(watch_code_changes(core)) if core.github else None
        try:
            yield
        finally:
            if watcher:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher
            if core.github:
                await core.github.aclose()
            if own_bus:
                await b.aclose()
            if own_pool:
                await p.close()

    app = FastAPI(
        title="Delta India control API",
        version="0.5.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.delta_env.value == "testnet" else None,
        redoc_url=None,
    )

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        is_page = request.url.path.startswith(("/ui", "/app", "/docs", "/openapi.json"))
        if not request.url.path.startswith(("/docs", "/openapi.json")):
            resp.headers.setdefault("Content-Security-Policy", PAGE_CSP if is_page else API_CSP)
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errs = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
        return JSONResponse({"error": "invalid_request", "detail": errs}, status_code=422)

    @app.exception_handler(ValueError)
    async def value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"error": "invalid_request", "detail": str(exc)}, status_code=422)

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    from api.routes import (
        auth,
        autopilot,
        backtests,
        bot,
        brackets,
        checkins,
        claudeplan,
        data,
        deploy,
        jarvis,
        jarvis_code,
        journal,
        market,
        mattermost,
        news,
        price_alerts,
        push,
        review,
        reviews,
        server,
        stats,
        stream,
        trading,
        ui,
        web,
        webhooks,
    )

    app.include_router(auth.router)
    app.include_router(trading.router)
    app.include_router(data.router)
    app.include_router(stream.router)
    app.include_router(push.router)
    app.include_router(market.router)
    app.include_router(ui.router)
    app.include_router(web.router)
    app.include_router(webhooks.router)
    app.include_router(backtests.router)
    app.include_router(journal.router)
    app.include_router(claudeplan.router)
    app.include_router(deploy.router)
    app.include_router(brackets.router)
    app.include_router(bot.router)
    app.include_router(autopilot.router)
    app.include_router(reviews.router)
    app.include_router(checkins.router)
    app.include_router(jarvis.router)
    app.include_router(jarvis_code.router)
    app.include_router(server.router)
    app.include_router(news.router)
    app.include_router(mattermost.router)
    app.include_router(price_alerts.router)
    app.include_router(stats.router)
    app.include_router(review.router)
    return app
