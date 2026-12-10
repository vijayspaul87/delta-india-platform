"""WS /stream: live orders, positions, fills, intent outcomes, alerts and agent health."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, cast

import orjson
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.deps import SESSION_COOKIE, AppState

log = logging.getLogger(__name__)
router = APIRouter(tags=["stream"])

STREAMS = ["acct.orders", "acct.positions", "acct.fills", "trade.outcomes", "alerts"]
AGENTS = ("market_data", "risk", "execution", "reconciliation", "alerts")


async def _snapshot(st: AppState) -> dict[str, Any]:
    pos = await st.pool.fetch(
        "SELECT symbol, size, entry_price, liquidation_price, unrealized_pnl FROM positions"
        " WHERE size <> 0"
    )
    orders = await st.pool.fetch(
        "SELECT id, symbol, side, order_type, size, unfilled_size, limit_price, stop_price,"
        " state, origin FROM orders WHERE state IN ('open', 'pending')"
    )
    kill = await st.pool.fetchrow("SELECT active, reason FROM kill_switch WHERE id = 1")
    return {
        "type": "snapshot",
        "positions": [dict(r) for r in pos],
        "open_orders": [dict(r) for r in orders],
        "kill_switch": dict(kill) if kill else None,
    }


async def _health(st: AppState) -> dict[str, Any]:
    return {"type": "health", "agents": {a: await st.bus.health(a) for a in AGENTS}}


def _dumps(obj: Any) -> str:
    return orjson.dumps(obj, default=str).decode()


@router.websocket("/stream")
async def stream(ws: WebSocket) -> None:
    st: AppState = ws.app.state.core
    origin = ws.headers.get("origin")
    if origin is not None and origin != st.settings.api_origin:
        await ws.close(code=4403)  # before accept: the handshake fails with HTTP 403
        return
    session = await st.auth.get_session(ws.cookies.get(SESSION_COOKIE))
    await ws.accept()
    if session is None:
        await ws.close(code=4401)  # after accept, so the page can tell "log in again"
        return
    token = ws.cookies.get(SESSION_COOKIE)
    closed = asyncio.Event()

    async def receiver() -> None:
        try:
            while True:
                msg = await ws.receive_text()
                if msg == "ping":
                    await ws.send_text(_dumps({"type": "pong", "ts": time.time()}))
        except (WebSocketDisconnect, RuntimeError):
            closed.set()

    recv = asyncio.create_task(receiver())
    try:
        await ws.send_text(_dumps(await _snapshot(st)))
        await ws.send_text(_dumps(await _health(st)))
        start_id = f"{int(time.time() * 1000)}-0"
        last = {st.bus.prefix + s: start_id for s in STREAMS}
        next_health = time.monotonic() + 5
        next_auth = time.monotonic() + 30
        while not closed.is_set():
            res = cast(
                list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]],
                await st.bus.redis.xread(last, count=100, block=1000),  # type: ignore[arg-type]
            )
            for name, entries in res or []:
                sname = name.decode()
                for entry_id, fields in entries:
                    last[sname] = entry_id.decode()
                    await ws.send_text(
                        _dumps(
                            {
                                "type": "event",
                                "stream": sname[len(st.bus.prefix) :],
                                "kind": fields[b"kind"].decode(),
                                "data": orjson.loads(fields[b"data"]),
                            }
                        )
                    )
            now = time.monotonic()
            if now >= next_health:
                await ws.send_text(_dumps(await _health(st)))
                next_health = now + 5
            if now >= next_auth:
                if await st.auth.get_session(token, touch=False) is None:
                    await ws.close(code=4401)
                    return
                next_auth = now + 30
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        recv.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await recv
