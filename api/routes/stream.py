"""WS /stream: live orders, positions, fills, intent outcomes, alerts, agent health, mark
prices and candles.

Client messages: "ping" -> pong; {"type": "candles", "symbol": "BTCUSD", "resolution": "1m"}
subscribes this connection to that chart's candle updates (symbol null to stop). Mark prices
are sent for every symbol, at most once a second per symbol (latest value wins).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.deps import SESSION_COOKIE, AppState
from engine.common import jsonx
from engine.common.agents import AGENTS

log = logging.getLogger(__name__)
router = APIRouter(tags=["stream"])

STREAMS = ["acct.orders", "acct.positions", "acct.fills", "trade.outcomes", "alerts"]
MARK_STREAM = "md.mark_price"
CANDLE_STREAM = "md.candles"
MAX_CANDLE_SUBS = 8  # charts on one screen
MARK_INTERVAL_S = 1.0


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
    return jsonx.dumps(obj, default=str).decode()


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
    # the charts on screen: (symbol, resolution) pairs (a multi-chart has several)
    candle_subs: set[tuple[str, str]] = set()

    async def receiver() -> None:
        try:
            while True:
                frame = await ws.receive()
                if frame["type"] == "websocket.disconnect":
                    break
                msg = frame.get("text") or (frame.get("bytes") or b"").decode("utf-8", "replace")
                if msg == "ping":
                    await ws.send_text(_dumps({"type": "pong", "ts": time.time()}))
                    continue
                try:
                    req = jsonx.loads(msg)
                except jsonx.JSONDecodeError:
                    continue
                if isinstance(req, dict) and req.get("type") == "candles":
                    subs = req.get("subs")
                    if not isinstance(subs, list):  # one chart: {symbol, resolution}
                        subs = [req]
                    candle_subs.clear()
                    for x in subs[:MAX_CANDLE_SUBS]:
                        sym = x.get("symbol") if isinstance(x, dict) else None
                        res = x.get("resolution") if isinstance(x, dict) else None
                        if isinstance(sym, str) and isinstance(res, str):
                            candle_subs.add((sym[:40], res[:8]))
        except (WebSocketDisconnect, RuntimeError):
            pass
        closed.set()

    def wanted_candle(d: dict[str, Any]) -> bool:
        return (d.get("symbol"), d.get("resolution")) in candle_subs and not d.get("is_mark")

    recv = asyncio.create_task(receiver())
    try:
        await ws.send_text(_dumps(await _snapshot(st)))
        await ws.send_text(_dumps(await _health(st)))
        start_id = f"{int(time.time() * 1000)}-0"
        last = {st.bus.prefix + s: start_id for s in [*STREAMS, MARK_STREAM, CANDLE_STREAM]}
        marks: dict[str, Any] = {}  # symbol -> latest unsent mark event
        next_marks = time.monotonic()
        next_health = time.monotonic() + 5
        next_auth = time.monotonic() + 30
        while not closed.is_set():
            res = cast(
                list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]],
                await st.bus.redis.xread(last, count=100, block=1000),  # type: ignore[arg-type]
            )
            for name, entries in res or []:
                sname = name.decode()
                short = sname[len(st.bus.prefix) :]
                for entry_id, fields in entries:
                    last[sname] = entry_id.decode()
                    data = jsonx.loads(fields[b"data"])
                    ev = {
                        "type": "event",
                        "stream": short,
                        "kind": fields[b"kind"].decode(),
                        "data": data,
                    }
                    if short == MARK_STREAM:
                        marks[str(data.get("symbol"))] = ev
                        continue
                    if short == CANDLE_STREAM and not wanted_candle(data):
                        continue
                    await ws.send_text(_dumps(ev))
            now = time.monotonic()
            if marks and now >= next_marks:
                for ev in marks.values():
                    await ws.send_text(_dumps(ev))
                marks.clear()
                next_marks = now + MARK_INTERVAL_S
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
