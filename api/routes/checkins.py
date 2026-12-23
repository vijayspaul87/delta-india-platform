"""Market journal in the app: the AI analyst's check-ins every 15 minutes per symbol (the same
questions answered, one checkable call), how each call turned out, and the scorecard.

Read-only analysis (engine/analysis/marketjournal.py): nothing here places, changes or cancels
an order, so no step-up. "Ask now" shares /ask's daily limit (AI_DAILY_LIMIT) and is audited.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from api.deps import Ctx, ctx
from api.routes.reviews import _count, _off
from engine.analysis import marketjournal as mj
from engine.analysis import tradereview as tr
from engine.common import claudecli

router = APIRouter(tags=["checkins"])


def _symbols(c: Ctx) -> list[str]:
    return [s.strip().upper() for s in c.st.settings.ai_checkin_symbols.split(",") if s.strip()]


@router.get("/checkins")
async def checkins(
    symbol: str | None = Query(None, max_length=20),
    limit: int = Query(30, ge=1, le=200),
    days: int = Query(14, ge=1, le=90),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Journal -> Market: the newest check-ins (all symbols, or one) and a scorecard per
    symbol."""
    s = c.st.settings
    syms = _symbols(c)
    sym = symbol.upper() if symbol else None
    rows = await c.st.pool.fetch(
        "SELECT * FROM market_checkins WHERE ($1::text IS NULL OR symbol = $1)"
        " ORDER BY created_at DESC, id DESC LIMIT $2",
        sym,
        limit,
    )
    return {
        "on": claudecli.ai_on(s) and s.ai_checkin_enabled,
        "every_min": s.ai_checkin_minutes,
        "symbols": syms,
        "questions": [{"key": k, "q": q} for k, q in mj.QUESTIONS],
        "scorecards": {x: await mj.scorecard(c.st.pool, x, days) for x in syms},
        "items": [mj.row(r) for r in rows],
    }


@router.post("/checkins/{symbol}")
async def ask_now(symbol: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Ask the questions for one symbol now (on top of the 15-minute check-ins)."""
    sym = symbol.upper()
    if sym not in _symbols(c):
        raise HTTPException(404, {"error": "unknown_symbol", "detail": f"{sym} is not journaled"})
    _off(c)
    await _count(c)
    try:
        got = await mj.ask(c.st.settings, c.st.pool, sym)
    except tr.ReviewError as e:
        raise HTTPException(502, {"error": "ai_failed", "detail": str(e)}) from e
    if got is None:
        raise HTTPException(409, {"error": "no_data", "detail": f"No candles for {sym} yet"})
    f, ci = got
    r = await mj.save(c.st.pool, f, ci, by=c.actor)
    await c.audit("ai.checkin", sym, id=r["id"])
    return mj.row(r)
