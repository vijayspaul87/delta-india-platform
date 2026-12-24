"""The weekly review page: what the daily paper tuner changed (with Undo) and the live settings
changes waiting for the owner, and which Claude models the app uses.

Undo touches a strategy's PAPER settings only, so it needs no step-up. Nothing here changes a live
setting: a suggestion is approved with POST /jarvis/proposals/{id}/approve, which saves it through
PUT /strategies/{name}/params (validated, step-up when the strategy trades, audited).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from api.deps import Ctx, ctx
from engine.analysis import modelcheck, papertolive, papertuner

router = APIRouter(tags=["review"])


@router.get("/review/weekly")
async def weekly_review(
    days: int = Query(7, ge=1, le=90),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The paper changes of the last `days` with their evidence, the tuner's last pass, and the
    suggested changes to live settings that wait for the owner, the paper settings on
    their way to such a card, and the Claude models (read-only:
    a model is changed in .env)."""
    return {
        "days": days,
        "changes": await papertuner.changes(c.st.pool, days),
        "last_run": await papertuner.last_run(c.st.pool),
        "suggestions": await papertuner.suggestions(c.st.pool),
        "to_live": await papertolive.progress(c.st.pool),
        "models": await modelcheck.status(c.st.pool, c.st.settings),
    }


@router.post("/review/paper/{log_id}/undo")
async def undo_paper_change(log_id: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Put back the paper settings from before one of the tuner's changes."""
    row = await c.st.pool.fetchrow(
        "SELECT strategy, before, after FROM paper_tuning_log WHERE id = $1", log_id
    )
    if row is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No paper change {log_id}"})
    ok, text = await papertuner.undo(c.st.pool, log_id, c.actor)
    if not ok:
        raise HTTPException(409, {"error": "not_undone", "detail": text})
    await c.audit(
        "review.paper_undo",
        row["strategy"],
        before=papertuner.load(row["after"]),
        after=papertuner.load(row["before"]),
    )
    return {"id": log_id, "undone": True, "detail": text}
