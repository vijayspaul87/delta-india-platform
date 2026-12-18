"""Jarvis deploy flow (engine/jarvis/codeflow.py): code changes from a sentence to the server.

Jarvis only drafts. Sending a change to Claude Code (a GitHub issue), merging the tested pull
request and deploying are the owner's, each behind step-up; the deploy itself goes through
the host deployer like the Deploy button (health check, automatic roll back).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.jarvis import codeflow

router = APIRouter(tags=["jarvis"])


class CodeBody(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    request: str = Field(min_length=20, max_length=4000)
    acceptance: str | None = Field(default=None, max_length=1500)
    idea_id: int | None = None


class MergeBody(BaseModel):
    when_flat: bool = False
    confirm: str


def _ts(v: Any) -> str | None:
    return v.isoformat() if v else None


def _row(r: Any, repo: str) -> dict[str, Any]:
    base = f"https://github.com/{repo}" if repo else None
    return {
        "id": r["id"], "created_at": _ts(r["created_at"]), "updated_at": _ts(r["updated_at"]),
        "created_by": r["created_by"], "task_id": r["task_id"], "title": r["title"],
        "request": r["request"], "acceptance": r["acceptance"], "status": r["status"],
        "message": r["message"], "issue": r["issue_number"], "pr": r["pr_number"],
        "branch": r["branch"], "ci": r["ci"], "files": jload(r["files"]) or [],
        "merge_sha": r["merge_sha"], "when_flat": r["when_flat"], "deploy_id": r["deploy_id"],
        "sent_by": r["sent_by"], "merged_by": r["merged_by"],
        "issue_url": f"{base}/issues/{r['issue_number']}" if base and r["issue_number"] else None,
        "pr_url": f"{base}/pull/{r['pr_number']}" if base and r["pr_number"] else None,
    }  # fmt: skip


def _gh(c: Ctx) -> codeflow.GitHub:
    if c.st.github is None:
        raise HTTPException(409, {"error": "not_set_up", "detail": "The deploy flow is not set"
                                  " up: JARVIS_GITHUB_TOKEN and JARVIS_GITHUB_REPO in the"
                                  " server's .env (docs/SERVER_RUNBOOK.md)."})  # fmt: skip
    gh: codeflow.GitHub = c.st.github
    return gh


async def _get(c: Ctx, cid: int) -> Any:
    r = await c.st.pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)
    if r is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No change {cid}"})
    return r


@router.get("/jarvis/code")
async def code_changes(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    rows = await c.st.pool.fetch("SELECT * FROM jarvis_code_changes ORDER BY id DESC LIMIT 20")
    repo = c.st.github.repo if c.st.github else ""
    return {"configured": c.st.github is not None, "repo": repo or None,
            "changes": [_row(r, repo) for r in rows]}  # fmt: skip


@router.post("/jarvis/code", status_code=201)
async def draft(body: CodeBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The owner's own change (or one from the build list): drafted, not sent."""
    cid, msg = await codeflow.create(c.st.pool, c.actor, body.title, body.request,
                                     body.acceptance, idea_id=body.idea_id)  # fmt: skip
    if cid is None:
        raise HTTPException(422, {"error": "refused", "detail": msg})
    await c.audit("jarvis.code.draft", str(cid), title=body.title)
    return {"id": cid, "status": "proposed", "detail": msg}


@router.post("/jarvis/code/{cid}/send")
async def send(cid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    r = await _get(c, cid)
    if r["status"] != "proposed":
        raise HTTPException(409, {"error": "not_proposed", "detail": f"Already {r['status']}."})
    gh = _gh(c)
    c.require_stepup("sending a code change to Claude Code")
    try:
        number = await codeflow.send(c.st.pool, c.st.bus, gh, cid, c.actor)
    except ValueError as e:
        raise HTTPException(422, {"error": "refused", "detail": str(e)}) from None
    except codeflow.GitHubError as e:
        raise HTTPException(502, {"error": "github", "detail": str(e)}) from None
    await c.audit("jarvis.code.send", str(cid), issue=number, title=r["title"])
    return {"id": cid, "status": "sent", "issue": number}


@router.post("/jarvis/code/{cid}/merge")
async def merge(cid: int, body: MergeBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    if body.confirm != "DEPLOY":
        raise HTTPException(400, {"error": "confirm", "detail": "type DEPLOY to confirm"})
    r = await _get(c, cid)
    if r["status"] != "ready":
        raise HTTPException(409, {"error": "not_ready", "detail": f"It is {r['status']}."})
    gh = _gh(c)
    c.require_stepup("merging and deploying a code change")
    try:
        sha = await codeflow.merge(c.st.pool, c.st.bus, gh, cid, c.actor, body.when_flat)
    except ValueError as e:
        raise HTTPException(409, {"error": "stale", "detail": str(e)}) from None
    except codeflow.GitHubError as e:
        raise HTTPException(502, {"error": "github", "detail": str(e)}) from None
    await c.audit("jarvis.code.merge", str(cid), pr=r["pr_number"], sha=sha,
                  when_flat=body.when_flat)  # fmt: skip
    return {"id": cid, "status": "merged", "sha": sha}


@router.post("/jarvis/code/{cid}/reject")
async def reject(cid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Drop a change before it is merged (a draft, or one Claude is on). Never needs step-up."""
    r = await _get(c, cid)
    if r["status"] not in ("proposed", "sent", "pr", "ready", "ci_failed"):
        raise HTTPException(409, {"error": "too_late", "detail": f"It is {r['status']}."})
    new = "rejected" if r["status"] == "proposed" else "cancelled"
    await codeflow.set_status(c.st.pool, cid, r["status"], new, f"{new} by the owner")
    if r["issue_number"] and c.st.github is not None:
        try:
            await c.st.github.comment(r["issue_number"], "Cancelled by the owner in TradeArena.")
            await c.st.github.close_issue(r["issue_number"])
        except codeflow.GitHubError:
            pass  # the change is dropped here either way; the issue can be closed by hand
    await c.audit(f"jarvis.code.{new}", str(cid), title=r["title"])
    return {"id": cid, "status": new}
