"""Deploy button: read what the host-side deployer saw, and ask it to deploy or roll back.

The API never runs git or Docker. It inserts a row into deploy_requests; the deployer
(engine/scripts/deployer.py, a systemd timer on the VPS) picks it up within ~30 s.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.common.trading.streams import ALERTS

router = APIRouter(tags=["deploy"])
STALE = timedelta(minutes=3)


class DeployBody(BaseModel):
    kind: Literal["deploy", "rollback"] = "deploy"
    target: str = Field(pattern=r"^[0-9a-f]{40}$")
    when_flat: bool = False
    confirm: str


@router.get("/deploy")
async def deploy_status(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    pool = c.st.pool
    st = await pool.fetchrow("SELECT * FROM deploy_state WHERE id = 1")
    reqs = await pool.fetch(
        "SELECT id, kind, target, when_flat, status, requested_by, requested_at, previous,"
        " started_at, finished_at, message, log FROM deploy_requests ORDER BY id DESC LIMIT 20"
    )
    open_positions = await pool.fetchval("SELECT count(*) FROM positions WHERE size <> 0")
    state = None
    if st:
        state = {
            "head": st["head"],
            "origin_main": st["origin_main"],
            "pending": jload(st["pending"]) or [],
            "recent": jload(st["recent"]) or [],
            "require_ci": st["require_ci"],
            "fetch_error": st["fetch_error"],
            "checked_at": st["checked_at"],
            "deployer_alive": datetime.now(UTC) - st["checked_at"] < STALE,
        }
    return {"state": state, "requests": [dict(r) for r in reqs], "open_positions": open_positions}


class DeployRefused(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code, self.detail = code, detail


async def queue_deploy(
    pool: Any,
    bus: Any,
    kind: str,
    target: str,
    when_flat: bool,
    actor: str,
    ip: str | None = None,
) -> int:
    """Queue a deploy / roll back for the host-side deployer (app and Mattermost /deploy).
    The caller has already confirmed it is the owner (step-up or authenticator code)."""
    st = await pool.fetchrow("SELECT * FROM deploy_state WHERE id = 1")
    if st is None or datetime.now(UTC) - st["checked_at"] >= STALE:
        raise DeployRefused("deployer_offline", "the server's deployer has not reported recently")
    if kind == "deploy":
        found = next((x for x in jload(st["pending"]) or [] if x["sha"] == target), None)
        if found is None:
            raise DeployRefused("unknown_commit", "not a commit waiting on origin/main")
        if st["require_ci"] and found.get("ci") != "success":
            raise DeployRefused("ci_not_green", f"CI: {found.get('ci')}")
    else:
        recent = [x["sha"] for x in jload(st["recent"]) or []]
        if target not in recent[1:]:
            raise DeployRefused("unknown_commit", "roll back only to an earlier deployed commit")
    try:
        rid: int = await pool.fetchval(
            "INSERT INTO deploy_requests (kind, target, when_flat, requested_by)"
            " VALUES ($1,$2,$3,$4) RETURNING id",
            kind,
            target,
            when_flat,
            actor,
        )
    except asyncpg.UniqueViolationError:
        raise DeployRefused("busy", "another deploy is already waiting or running") from None
    await bus.publish_json(
        ALERTS,
        "deploy.requested",
        {
            "severity": "important",
            "title": f"{kind.capitalize()} requested",
            "commit": target[:7],
            "by": actor,
            "ip": ip,
            "when_flat": when_flat,
        },
    )
    return rid


@router.post("/deploy")
async def request_deploy(body: DeployBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    if body.confirm != "DEPLOY":
        raise HTTPException(400, {"error": "confirm", "detail": "type DEPLOY to confirm"})
    c.require_stepup("deploying a new version")
    try:
        rid = await queue_deploy(
            c.st.pool, c.st.bus, body.kind, body.target, body.when_flat, c.actor, ip=c.ip
        )
    except DeployRefused as e:
        raise HTTPException(409, {"error": e.code, "detail": e.detail}) from None
    await c.audit(f"deploy.{body.kind}", body.target, when_flat=body.when_flat, request=rid)
    return {"id": rid, "status": "pending"}


@router.post("/deploy/{rid}/cancel")
async def cancel_deploy(rid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    n = await c.st.pool.fetchval(
        "WITH u AS (UPDATE deploy_requests SET status = 'cancelled', finished_at = now(),"
        " message = $2 WHERE id = $1 AND status IN ('pending','waiting_flat') RETURNING 1)"
        " SELECT count(*) FROM u",
        rid,
        f"cancelled by {c.actor}",
    )
    if not n:
        raise HTTPException(409, {"error": "not_cancellable", "detail": "not waiting"})
    await c.audit("deploy.cancel", str(rid))
    return {"id": rid, "status": "cancelled"}
