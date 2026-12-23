"""Settings -> Claude plan: connect the owner's Claude subscription from the app, no SSH.

The API never runs Claude Code's sign-in or touches .env: it inserts a row into
claude_connect (after a fresh passkey/TOTP check); the host-side deployer picks it up within
~30 s, runs `claude setup-token`, and puts the sign-in link in the row. The owner signs in (any
browser, e.g. the phone) and posts the code it shows; the deployer types it in and writes the
token straight into .env (engine/scripts/claudeconnect.py). The token never comes back here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints

from api.deps import Ctx, ctx
from engine.common import claudecli

router = APIRouter(tags=["claude-plan"])
OPEN = ("pending", "starting", "link", "code", "saving")
STALE = timedelta(minutes=15)  # an open sign-in older than this is dead
DEPLOYER_STALE = timedelta(minutes=3)
TOKEN_DAYS = 365  # `claude setup-token` makes a one-year token


class CodeBody(BaseModel):
    # spaces around a pasted code are trimmed first (phone keyboards add them)
    code: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=8, max_length=600, pattern=r"^[A-Za-z0-9_\-#.~=]+$"
        ),
    ]


def _row(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "status": r["status"],
        "url": r["url"] if r["status"] == "link" else None,
        "message": r["message"],
        "requested_at": r["requested_at"],
        "finished_at": r["finished_at"],
    }


async def plan_state(pool: Any, s: Any) -> dict[str, Any]:
    """What the screen and Jarvis's health check show."""
    last = await pool.fetchrow("SELECT * FROM claude_connect ORDER BY id DESC LIMIT 1")
    done = await pool.fetchval("SELECT max(finished_at) FROM claude_connect WHERE status = 'done'")
    seen = await pool.fetchval("SELECT checked_at FROM deploy_state WHERE id = 1")
    return {
        "backend": claudecli.backend_text(s),
        "plan_on": claudecli.cli_on(s),
        "api_key": bool(s.anthropic_api_key),
        "connected_at": done,
        "renew_by": done + timedelta(days=TOKEN_DAYS) if done else None,
        # while it runs a sign-in the deployer is busy and stops reporting: that is fine
        "deployer_alive": bool(seen and datetime.now(UTC) - seen < DEPLOYER_STALE)
        or bool(
            last and last["status"] in OPEN[1:] and datetime.now(UTC) - last["updated_at"] < STALE
        ),
        "request": _row(last) if last else None,
    }


@router.get("/claude-plan")
async def status(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    return await plan_state(c.st.pool, c.st.settings)


@router.post("/claude-plan/connect")
async def start(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("connecting the Claude plan")
    pool = c.st.pool
    await pool.execute(
        "UPDATE claude_connect SET status = 'failed', message = 'timed out', finished_at = now()"
        " WHERE status = ANY($1) AND updated_at < now() - $2::interval",
        list(OPEN),
        STALE,
    )
    busy = await pool.fetchval(
        "SELECT id FROM claude_connect WHERE status = ANY($1) LIMIT 1", list(OPEN)
    )
    if busy:
        raise HTTPException(409, {"error": "busy", "detail": "A sign-in is already running."})
    rid = await pool.fetchval(
        "INSERT INTO claude_connect (requested_by, message) VALUES ($1,"
        " 'Waiting for the server (up to 30 s)') RETURNING id",
        c.actor,
    )
    await c.audit("claude_plan.connect", str(rid))
    return {"id": rid, "status": "pending"}


@router.post("/claude-plan/{rid}/code")
async def code(rid: int, body: CodeBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("connecting the Claude plan")
    n = await c.st.pool.fetchval(
        "WITH u AS (UPDATE claude_connect SET status = 'code', code = $2, updated_at = now(),"
        " message = 'Code received: the server is checking it'"
        " WHERE id = $1 AND status = 'link' RETURNING 1) SELECT count(*) FROM u",
        rid,
        body.code.strip(),
    )
    if not n:
        raise HTTPException(409, {"error": "not_waiting", "detail": "Not waiting for a code."})
    await c.audit("claude_plan.code", str(rid))  # the code itself is never audited
    return {"id": rid, "status": "code"}


@router.post("/claude-plan/{rid}/cancel")
async def cancel(rid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    n = await c.st.pool.fetchval(
        "WITH u AS (UPDATE claude_connect SET status = 'cancelled', code = NULL,"
        " finished_at = now(), message = $2 WHERE id = $1 AND status = ANY($3) RETURNING 1)"
        " SELECT count(*) FROM u",
        rid,
        f"cancelled by {c.actor}",
        list(OPEN),
    )
    if not n:
        raise HTTPException(409, {"error": "not_cancellable", "detail": "Nothing to cancel."})
    await c.audit("claude_plan.cancel", str(rid))
    return {"id": rid, "status": "cancelled"}
