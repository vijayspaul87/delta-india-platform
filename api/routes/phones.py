"""Live P&L for the small Android app (android/): pairing, and the feed it reads.

A phone gets a key of its own (shown once, only its hash is kept). It opens one thing: this
read-only feed of open positions' P&L after fees. No orders, balances or settings; removing the
phone ends it within seconds. Pairing needs a step-up. Like /inbound/tradingview, /inbound/phone
is the only path here meant to be reachable without Cloudflare Access (docs/phone-app.md).
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from decimal import Decimal
from typing import Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.deps import AppState, Ctx, client_ip, ctx, state
from engine.common import jsonx
from engine.common.trading.livepnl import live, open_rows

router = APIRouter(tags=["phones"])

FEED_PATH = "/inbound/phone/pnl"
MARK_STREAM = "md.mark_price"
EVERY_S = 1.0
SAME_S = 5.0  # sent again when nothing changed, so the phone can tell a dead line from a calm one
CHECK_S = 5.0  # is the phone still allowed?
FAIL_LIMIT = 20  # wrong keys per IP per 10 min
MAX_PHONES = 5


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class NewPhone(BaseModel):
    name: str = Field(default="My phone", min_length=1, max_length=40)


@router.get("/phones")
async def phones(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.pool.fetch(
        "SELECT id, name, created_at, last_seen_at FROM phones WHERE user_id = $1"
        " ORDER BY created_at",
        c.session.user.id,
    )
    return [dict(r) for r in rows]


@router.post("/phones", status_code=201)
async def pair(body: NewPhone, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("Connecting a phone")
    n = await c.st.pool.fetchval(
        "SELECT count(*) FROM phones WHERE user_id = $1", c.session.user.id
    )
    if n >= MAX_PHONES:
        raise HTTPException(409, {"error": "too_many_phones", "detail": "Remove one first."})
    token = secrets.token_urlsafe(32)
    pid = await c.st.pool.fetchval(
        "INSERT INTO phones (user_id, name, token_hash) VALUES ($1, $2, $3) RETURNING id",
        c.session.user.id,
        body.name,
        _hash(token),
    )
    await c.audit("api.phone_pair", str(pid), name=body.name)
    return {"id": pid, "token": token, "url": c.st.settings.api_origin.rstrip("/") + FEED_PATH}


@router.delete("/phones/{phone_id}")
async def remove(phone_id: uuid.UUID, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    n = await c.st.pool.execute(
        "DELETE FROM phones WHERE id = $1 AND user_id = $2", phone_id, c.session.user.id
    )
    await c.audit("api.phone_remove", str(phone_id))
    return {"removed": n.endswith(" 1")}


async def _phone(request: Request, st: AppState) -> uuid.UUID:
    ip = client_ip(request, st.settings)
    k = f"{st.bus.prefix}phone:fail:{ip}:{int(time.time() // 600)}"
    if int(await st.bus.redis.get(k) or 0) >= FAIL_LIMIT:
        raise HTTPException(429, {"error": "rate_limited"})
    kind, _, token = request.headers.get("authorization", "").partition(" ")
    if kind.lower() == "bearer" and token:
        pid: uuid.UUID | None = await st.pool.fetchval(
            "UPDATE phones SET last_seen_at = now() WHERE token_hash = $1 RETURNING id",
            _hash(token),
        )
        if pid is not None:
            return pid
    await st.bus.redis.incr(k)
    await st.bus.redis.expire(k, 1200)
    raise HTTPException(401, {"error": "unknown_phone"})


def message(rows: list[dict[str, Any]], marks: dict[str, Decimal]) -> dict[str, Any]:
    ps = live(rows, marks)
    return {
        "rows": [{"n": p.name, "p": round(p.net, 2)} for p in ps],
        "total": round(sum(p.net for p in ps), 2),
    }


async def feed(
    st: AppState, phone: uuid.UUID, gone: Callable[[], Awaitable[bool]]
) -> AsyncIterator[str]:
    """One line of JSON a second while something changes, else every SAME_S."""
    marks: dict[str, Decimal] = {}
    name = st.bus.prefix + MARK_STREAM
    last = f"{int(time.time() * 1000)}-0"
    said, said_at, checked = None, 0.0, time.monotonic()
    while not await gone():
        now = time.monotonic()
        if now - checked >= CHECK_S:
            checked = now
            if not await st.pool.fetchval(
                "UPDATE phones SET last_seen_at = now() WHERE id = $1 RETURNING true", phone
            ):
                return
        msg = message(await open_rows(st.pool), marks)
        if msg != said or now - said_at >= SAME_S:
            said, said_at = msg, now
            yield jsonx.dumps(msg).decode() + "\n"
        await asyncio.sleep(max(0.0, EVERY_S - (time.monotonic() - now)))
        res = cast(
            list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]],
            await st.bus.redis.xread({name: last}, count=500),
        )
        for _, entries in res or []:
            for entry_id, fields in entries:
                last = entry_id.decode()
                d = jsonx.loads(fields[b"data"])
                marks[str(d["symbol"])] = Decimal(str(d["price"]))


@router.get(FEED_PATH)
async def phone_pnl(request: Request, st: AppState = Depends(state)) -> StreamingResponse:  # noqa: B008
    phone = await _phone(request, st)
    return StreamingResponse(
        feed(st, phone, request.is_disconnected),
        # not cached or held back on the way: each line must reach the phone at once
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
