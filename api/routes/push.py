"""Web Push subscriptions for this user's browsers, and a test alert per severity."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl

from api.deps import Ctx, ctx
from engine.common import alertroute, jsonx
from engine.common.trading.streams import ALERTS

router = APIRouter(prefix="/push", tags=["alerts"])


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=16, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


class Subscription(BaseModel):
    endpoint: HttpUrl
    keys: PushKeys


class Unsubscribe(BaseModel):
    endpoint: HttpUrl


class TestAlert(BaseModel):
    severity: Literal["info", "important", "critical"] = "info"


@router.get("/vapid-public-key")
async def vapid_public_key(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    key = c.st.settings.vapid_public_key
    if not key:
        raise HTTPException(404, {"error": "web_push_not_configured"})
    return {"key": key}


class RouteBody(BaseModel):
    strong_only: bool


@router.get("/route")
async def alert_route(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Which trade ideas leave the app: STRONG only, or all of them."""
    return await alertroute.board(c.st.pool)


@router.put("/route")
async def set_alert_route(body: RouteBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Notifications only, no trade changes: no step-up."""
    if await alertroute.switch(c.st.pool, body.strong_only, c.actor):
        await c.audit("alerts.route", "phone", before={"strong_only": not body.strong_only},
                      after={"strong_only": body.strong_only})  # fmt: skip
    return await alertroute.board(c.st.pool)


@router.post("/subscribe")
async def subscribe(body: Subscription, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    endpoint = str(body.endpoint)
    if not endpoint.startswith("https://"):
        raise HTTPException(422, {"error": "endpoint_must_be_https"})
    await c.st.pool.execute(
        "INSERT INTO push_subscriptions (endpoint, user_id, keys) VALUES ($1, $2, $3::jsonb)"
        " ON CONFLICT (endpoint) DO UPDATE SET user_id = $2, keys = $3::jsonb,"
        " last_error = NULL",
        endpoint,
        c.session.user.id,
        jsonx.dumps(body.keys.model_dump()).decode(),
    )
    await c.audit("api.push_subscribe", endpoint.split("/")[2])
    return {"subscribed": True}


@router.delete("/subscribe")
async def unsubscribe(body: Unsubscribe, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    n = await c.st.pool.execute(
        "DELETE FROM push_subscriptions WHERE endpoint = $1 AND user_id = $2",
        str(body.endpoint),
        c.session.user.id,
    )
    await c.audit("api.push_unsubscribe", str(body.endpoint).split("/")[2])
    return {"removed": n.endswith(" 1")}


@router.post("/test")
async def test_alert(body: TestAlert, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Send a test alert through the Alert agent (checks routing end to end)."""
    await c.st.bus.publish_json(
        ALERTS,
        "test",
        {"severity": body.severity, "by": c.actor, "note": f"test {body.severity} alert"},
    )
    await c.audit("api.alert_test", body.severity)
    return {"queued": True, "severity": body.severity}


class PnlTicker(BaseModel):
    endpoint: HttpUrl
    mode: Literal["off", "sign", "amounts"]


@router.get("/pnl-ticker")
async def pnl_ticker_get(endpoint: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """This device's lock-screen P&L choice (None: not subscribed) and the last one sent."""
    r = await c.st.pool.fetchrow(
        "SELECT pnl_ticker AS mode, pnl_sent_at AS sent_at, pnl_error AS error,"
        " EXISTS (SELECT 1 FROM positions WHERE size <> 0) AS open"
        " FROM push_subscriptions WHERE endpoint = $1 AND user_id = $2",
        endpoint,
        c.session.user.id,
    )
    return dict(r) if r else {"mode": None}


@router.put("/pnl-ticker")
async def pnl_ticker_put(body: PnlTicker, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """P&L on this phone's lock screen: off, profit / loss only, or with amounts.
    Saving it (again) sends one within seconds."""
    r = await c.st.pool.fetchval(
        "UPDATE push_subscriptions SET pnl_ticker = $3, pnl_sent_at = NULL, pnl_error = NULL"
        " WHERE endpoint = $1 AND user_id = $2"
        " RETURNING endpoint",
        str(body.endpoint),
        c.session.user.id,
        body.mode,
    )
    if r is None:
        raise HTTPException(404, {"error": "not_subscribed",
                                  "detail": "Turn on alerts on this device first."})  # fmt: skip
    await c.audit("api.pnl_ticker", str(body.endpoint).split("/")[2], mode=body.mode)
    return {"mode": body.mode}
