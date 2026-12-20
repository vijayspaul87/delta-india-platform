"""Report card for your own trades and the bots' edge check (engine/common/trading/mycard.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from api.deps import Ctx, ctx
from engine.common.trading.mycard import edges_card, my_card

router = APIRouter(tags=["stats"])


@router.get("/stats/mine")
async def my_report_card(
    days: int = Query(90, ge=1, le=730),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Your own closed trades in the last `days`: where you make and lose money, and fills
    against your plan. Your bot / strategy trades are left out (the Bot page has those)."""
    return await my_card(c.st.pool, days)


@router.get("/stats/edges")
async def edges(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Each bot / strategy: its last 20 trades against its own record (edge-fading guard)."""
    return await edges_card(c.st.pool)
