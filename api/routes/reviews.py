"""AI trade reviews in the app: the analysis of each trade (when it opened, when it closed),
questions asked about a trade or the market, and the digest of what to change.

Read-only analysis by Claude (engine/analysis/tradereview.py); nothing here places, changes or
cancels an order, so no step-up. Questions and on-demand reviews share /ask's daily limit
(AI_DAILY_LIMIT) and are audited.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.analysis import ai
from engine.analysis import tradereview as tr
from engine.common import claudecli

router = APIRouter(tags=["reviews"])


class AskBody(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


def _row(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "trade_key": r["trade_key"],
        "mode": r["mode"],
        "strategy": r["strategy"],
        "symbol": r["symbol"],
        "side": r["side"],
        "phase": r["phase"],
        "question": r["question"],
        "grade": r["grade"],
        "verdict": r["verdict"],
        "analysis": r["analysis"],
        "improve": r["improve"],
        "tags": list(r["tags"] or []),
        "r": r["r_mult"],
        "by": r["created_by"],
        "at": r["created_at"],
    }


def _off(c: Ctx) -> None:
    if not claudecli.ai_on(c.st.settings):
        raise HTTPException(
            503,
            {
                "error": "ai_off",
                "detail": "The AI analyst is off: no CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY.",
            },
        )


async def _count(c: Ctx) -> None:
    """One more AI request today (shared with Mattermost /ask)."""
    key = f"{c.st.bus.prefix}ai:count:{datetime.now(UTC):%Y%m%d}"
    n = await c.st.bus.redis.incr(key)
    await c.st.bus.redis.expire(key, 2 * 86400)
    if n > c.st.settings.ai_daily_limit:
        raise HTTPException(
            429,
            {"error": "limit", "detail": f"Daily limit of {c.st.settings.ai_daily_limit} reached"},
        )


@router.get("/reviews")
async def reviews_for(
    keys: str = Query(..., max_length=8000),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, list[dict[str, Any]]]:
    """Reviews and questions per journal key, oldest first."""
    ks = [k for k in keys.split(",") if k][:200]
    rows = await c.st.pool.fetch(
        "SELECT * FROM trade_reviews WHERE trade_key = ANY($1::text[]) ORDER BY created_at, id",
        ks,
    )
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in ks}
    for r in rows:
        out[r["trade_key"]].append(_row(r))
    return out


@router.get("/reviews/feed")
async def feed(
    days: int = Query(7, ge=1, le=90),
    limit: int = Query(40, ge=1, le=200),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Journal -> Analysis: the latest digests, the tally of recent reviews, the newest reviews
    and questions."""
    digests = await c.st.pool.fetch(
        "SELECT id, created_at, days, trades, changes, text FROM improvement_digests"
        " ORDER BY created_at DESC LIMIT 5"
    )
    rows = await c.st.pool.fetch(
        "SELECT * FROM trade_reviews ORDER BY created_at DESC, id DESC LIMIT $1", limit
    )
    t = await tr.tally(c.st.pool, days)
    t.pop("notes", None)
    return {
        "ai_on": claudecli.ai_on(c.st.settings),
        "digests": [
            {
                "id": d["id"],
                "at": d["created_at"],
                "days": d["days"],
                "trades": d["trades"],
                "changes": jload(d["changes"]),
                "text": d["text"],
            }
            for d in digests
        ],
        "tally": t,
        "recent": [_row(r) for r in rows],
    }


@router.post("/reviews/{key}/analyze")
async def analyze(key: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Review one trade now (its open, or its close once closed); replaces an earlier one."""
    _off(c)
    facts = await tr.facts_for_key(c.st.pool, key)
    if facts is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"no trade {key}"})
    await _count(c)
    phase = "close" if facts.get("closed_at") else "open"
    try:
        rv = await tr.review_trade(c.st.settings, c.st.pool, facts, phase)
    except tr.ReviewError as e:
        raise HTTPException(
            502, {"error": "ai_failed", "detail": f"The AI review failed: {e}"}
        ) from e
    await tr.save(c.st.pool, facts, phase, rv, by=c.actor)
    await c.audit("ai.review", key, phase=phase)
    return {"phase": phase, **rv.as_row()}


@router.post("/reviews/{key}/ask")
async def ask_about(key: str, body: AskBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """A question about one trade; the answer is kept on that trade's journal."""
    _off(c)
    facts = await tr.facts_for_key(c.st.pool, key)
    if facts is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"no trade {key}"})
    await _count(c)
    try:
        text, model = await tr.ask_trade(c.st.settings, c.st.pool, facts, body.question)
    except tr.ReviewError as e:
        raise HTTPException(
            502, {"error": "ai_failed", "detail": f"The AI analyst failed: {e}"}
        ) from e
    await tr.save_question(c.st.pool, facts, body.question, text, model, c.actor)
    await c.audit("ai.ask", key, question=body.question)
    return {"question": body.question, "answer": text}


@router.post("/reviews/ask")
async def ask_general(body: AskBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """/ask from the app: market / account / strategy questions, kept in Journal -> Analysis."""
    _off(c)
    await _count(c)
    a = await ai.ask(c.st.settings, c.st.pool, body.question)
    if a.ok:
        await tr.save_question(c.st.pool, None, body.question, a.text, a.model, c.actor)
    await c.audit("ai.ask", None, question=body.question)
    return {"question": body.question, "answer": a.text, "ok": a.ok}


@router.post("/reviews/digest")
async def digest_now(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Write the digest now (normally daily, by the reviewer agent)."""
    _off(c)
    await _count(c)
    try:
        d = await tr.digest(c.st.settings, c.st.pool, 7)
    except tr.ReviewError as e:
        raise HTTPException(502, {"error": "ai_failed", "detail": f"The digest failed: {e}"}) from e
    await c.audit("ai.digest", None)
    if d is None:
        return {"text": "No reviewed trades in the last 7 days yet.", "changes": []}
    return {"text": d["text"], "changes": d.get("changes", [])}
