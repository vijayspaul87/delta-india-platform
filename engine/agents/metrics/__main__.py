"""Run the metrics exporter:  python -m engine.agents.metrics  (no Delta keys, read-only).

Listens on 0.0.0.0:9200 inside the compose network; Prometheus scrapes it. Never published.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import uvicorn

from engine.agents.metrics import AlertBridge, collect
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool
from engine.common.logging import setup_logging

Send = Callable[[dict[str, Any]], Awaitable[None]]


def make_app(pool: Any, bus: RedisBus) -> Callable[..., Awaitable[None]]:
    async def app(scope: dict[str, Any], receive: Any, send: Send) -> None:
        if scope["type"] != "http":
            return
        if scope["path"] == "/metrics":
            status, body = 200, (await collect(pool, bus)).encode()
            ctype = b"text/plain; version=0.0.4; charset=utf-8"
        else:
            status, body, ctype = 404, b"not found\n", b"text/plain"
        await send(
            {"type": "http.response.start", "status": status, "headers": [(b"content-type", ctype)]}
        )
        await send({"type": "http.response.body", "body": body})

    return app


PROMETHEUS = "http://prometheus:9090/api/v1/alerts"
log = logging.getLogger("metrics")


async def bridge_loop(bridge: AlertBridge, interval_s: float = 30) -> None:
    while True:
        try:
            await bridge.poll()
        except Exception:  # Prometheus not up yet, or restarting
            log.warning("prometheus alerts poll failed", exc_info=True)
        await asyncio.sleep(interval_s)


async def main() -> None:
    s = get_settings().model_copy(update={"agent_role": AgentRole.METRICS})
    setup_logging(s.log_level, s.log_format)
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    bus = RedisBus.from_url(s.redis_url)
    cfg = uvicorn.Config(
        make_app(pool, bus),
        host="0.0.0.0",  # noqa: S104 - compose network only, never published
        port=9200,
        log_level="warning",
        access_log=False,
    )
    async with httpx.AsyncClient(timeout=10) as http:

        async def fetch() -> list[dict[str, Any]]:
            r = await http.get(PROMETHEUS)
            r.raise_for_status()
            alerts: list[dict[str, Any]] = r.json()["data"]["alerts"]
            return alerts

        task = asyncio.create_task(bridge_loop(AlertBridge(bus, fetch)))
        try:
            await uvicorn.Server(cfg).serve()
        finally:
            task.cancel()
            await bus.aclose()
            await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
