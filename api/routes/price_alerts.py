"""Price alerts (full-screen chart): list, add, delete. Fired by the alerts agent
(engine/common/trading/pricealerts.py) to Mattermost, push and ntfy. No step-up: an alert
places no order. Audited."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx

router = APIRouter(tags=["alerts"])

MAX_ACTIVE = 50


class AlertBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    price: Decimal = Field(gt=0, le=Decimal(100_000_000))
    note: str = Field(default="", max_length=120)


@router.get("/price-alerts")
async def list_alerts(
    symbol: str | None = None,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    """Active alerts, then the last day's fired ones (newest first)."""
    rows = await c.st.pool.fetch(
        "SELECT id, symbol, price, note, created_at, active, triggered_at, triggered_price"
        " FROM price_alerts WHERE ($1::text IS NULL OR symbol = $1)"
        " AND (active OR triggered_at > now() - interval '1 day')"
        " ORDER BY active DESC, coalesce(triggered_at, created_at) DESC LIMIT 100",
        symbol,
    )
    return [dict(r) for r in rows]


@router.post("/price-alerts")
async def add_alert(body: AlertBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    sym = body.symbol.strip().upper()
    known = await c.st.pool.fetchval("SELECT 1 FROM products WHERE symbol = $1", sym)
    if not known:
        raise HTTPException(422, {"error": "unknown_symbol", "detail": sym})
    n = await c.st.pool.fetchval("SELECT count(*) FROM price_alerts WHERE active")
    if n >= MAX_ACTIVE:
        raise HTTPException(422, {"error": "too_many_alerts", "detail": f"max {MAX_ACTIVE}"})
    row = await c.st.pool.fetchrow(
        "INSERT INTO price_alerts (symbol, price, note, created_by) VALUES ($1, $2, $3, $4)"
        " RETURNING id, symbol, price, note, created_at, active, triggered_at, triggered_price",
        sym,
        body.price,
        body.note.strip(),
        c.actor,
    )
    await c.audit("api.price_alert.add", sym, price=str(body.price), note=body.note)
    return dict(row)


@router.delete("/price-alerts/{alert_id}")
async def delete_alert(alert_id: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    row = await c.st.pool.fetchrow(
        "DELETE FROM price_alerts WHERE id = $1 RETURNING symbol, price", alert_id
    )
    if row is None:
        raise HTTPException(404, {"error": "not_found"})
    await c.audit("api.price_alert.delete", row["symbol"], price=str(row["price"]))
    return {"deleted": alert_id}
