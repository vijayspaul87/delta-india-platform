"""Market news for the Dashboard: headlines that may move BTC / ETH (engine/agents/news)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from api.deps import Ctx, ctx

router = APIRouter(tags=["news"])


@router.get("/news")
async def news(
    hours: int = Query(24, ge=1, le=24 * 30),
    topic: Literal["crypto", "forex", "world"] | None = None,
    major_only: bool = False,
    critical_only: bool = False,
    limit: int = Query(30, ge=1, le=200),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    crit = c.st.settings.news_critical_score
    rows = await c.st.pool.fetch(
        "SELECT id, source, topic, title, link, summary, published_at, score, level, terms"
        " FROM news_items WHERE published_at > now() - make_interval(hours => $1)"
        " AND ($2::text IS NULL OR topic = $2) AND (NOT $3 OR level = 'major')"
        " AND score >= $5 ORDER BY (level = 'major') DESC, published_at DESC LIMIT $4",
        hours,
        topic,
        major_only,
        limit,
        crit if critical_only else 0,
    )
    return [{**dict(r), "terms": list(r["terms"]), "critical": r["score"] >= crit} for r in rows]
