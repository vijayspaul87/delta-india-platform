"""Auto-trading bot for the app: mode, caps, results and trades (read-only here; the mode and
caps are changed from Mattermost `/bot`, going live with the authenticator code)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from api.deps import Ctx, ctx
from engine.agents.setups.bot import Bot

router = APIRouter(tags=["bot"])


@router.get("/bot")
async def bot_status(
    limit: int = Query(50, ge=1, le=500),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    status = await Bot(c.st.pool, c.st.bus).status()
    trades = await c.st.pool.fetch("SELECT * FROM bot_trades ORDER BY id DESC LIMIT $1", limit)
    return {**status, "trades": [dict(r) for r in trades]}
