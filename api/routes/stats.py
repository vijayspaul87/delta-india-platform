"""Report card for your own trades, the bots' edge check (engine/common/trading/mycard.py)
and the Time Machine odds of a trade plan (engine/common/trading/timemachine.py)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from api.deps import Ctx, ctx
from engine.common.trading import timemachine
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


class OddsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=20)
    side: Literal["buy", "sell"]
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float = Field(gt=0)
    hours: float = Field(default=8, ge=1, le=24)


@router.post("/stats/odds")
async def plan_odds(body: OddsBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Time Machine (engine/common/trading/timemachine.py): this plan replayed 10,000 times on
    the symbol's last 60 days at this time of day, plus the real record of those days."""
    out = await timemachine.odds(
        c.st.pool, body.symbol.upper(), long=body.side == "buy", entry=body.entry,
        stop=body.stop, target=body.target, hours=body.hours,
    )  # fmt: skip
    if "error" in out:
        raise HTTPException(422, {"error": "odds", "detail": out["error"]})
    return out


class OddsBothBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=20)
    entry: float = Field(gt=0)
    stop_dist: float = Field(gt=0)
    target_dist: float = Field(gt=0)
    hours: float = Field(default=8, ge=1, le=24)


@router.post("/stats/odds/both")
async def plan_odds_both(body: OddsBothBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The chart's order card: the same stop / target distances as a long and as a short from
    the price now, each replayed like POST /stats/odds."""
    out = await timemachine.odds_both(
        c.st.pool, body.symbol.upper(), entry=body.entry, stop_dist=body.stop_dist,
        target_dist=body.target_dist, hours=body.hours,
    )  # fmt: skip
    if "error" in out:
        raise HTTPException(422, {"error": "odds", "detail": out["error"]})
    return out
