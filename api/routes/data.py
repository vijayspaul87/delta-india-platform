"""Read-only views: positions, orders, fills, closed positions, PnL, intents, audit, CSV."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from api.deps import Ctx, ctx
from engine.common.trading.limits import LimitStore
from engine.common.trading.pnl import closed_positions
from engine.common.trading.state import equity

router = APIRouter(tags=["data"])
MAX_ROWS = 1000


def _rows(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


@router.get("/positions")
async def positions(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.pool.fetch(
        "SELECT p.symbol, p.product_id, p.size, p.entry_price, p.liquidation_price, p.margin,"
        " p.unrealized_pnl, p.realized_pnl, p.updated_at,"
        " (SELECT price FROM mark_prices m WHERE m.symbol = p.symbol ORDER BY ts DESC LIMIT 1)"
        " AS mark_price FROM positions p WHERE p.size <> 0 ORDER BY p.symbol"
    )
    return _rows(rows)


@router.get("/orders/open")
async def open_orders(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.pool.fetch(
        "SELECT id, client_order_id, origin, symbol, side, order_type, stop_order_type, size,"
        " unfilled_size, limit_price, stop_price, reduce_only, post_only, time_in_force,"
        " state, created_at, updated_at FROM orders WHERE state IN ('open', 'pending')"
        " ORDER BY created_at DESC"
    )
    return _rows(rows)


@router.get("/orders/history")
async def order_history(
    symbol: str | None = None,
    origin: str | None = None,
    state: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT o.id, o.client_order_id, o.origin, o.symbol, o.side, o.order_type,"
        " o.stop_order_type, o.size, o.unfilled_size, o.limit_price, o.stop_price,"
        " o.average_fill_price, o.state, o.cancellation_reason, o.created_at, o.updated_at,"
        " i.id AS intent_id FROM orders o LEFT JOIN order_intents i ON i.id = o.intent_id"
        " WHERE ($1::text IS NULL OR o.symbol = $1) AND ($2::text IS NULL OR o.origin = $2)"
        " AND ($3::text IS NULL OR o.state = $3)"
        " AND ($4::timestamptz IS NULL OR o.created_at >= $4)"
        " AND ($5::timestamptz IS NULL OR o.created_at < $5)"
        " ORDER BY o.created_at DESC LIMIT $6",
        symbol,
        origin,
        state,
        since,
        until,
        limit,
    )
    return _rows(rows)


@router.get("/intents")
async def intents(
    status: str | None = None,
    limit: int = Query(100, ge=1, le=MAX_ROWS),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    """Every order request with its outcome, including Risk rejections and their reasons."""
    rows = await c.st.pool.fetch(
        "SELECT id, created_at, updated_at, origin, action, symbol, params, status,"
        " reject_reason, error, result FROM order_intents"
        " WHERE ($1::text IS NULL OR status = $1) ORDER BY created_at DESC LIMIT $2",
        status,
        limit,
    )
    return _rows(rows)


async def _fills(
    c: Ctx, symbol: str | None, since: datetime | None, until: datetime | None, limit: int
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT f.fill_id, f.ts, f.symbol, f.side, f.size, f.price, f.role, f.reason,"
        " f.order_id, f.client_order_id, COALESCE(f.origin, o.origin, 'external') AS origin"
        " FROM fills f LEFT JOIN orders o ON o.id = f.order_id"
        " WHERE ($1::text IS NULL OR f.symbol = $1)"
        " AND ($2::timestamptz IS NULL OR f.ts >= $2) AND ($3::timestamptz IS NULL OR f.ts < $3)"
        " ORDER BY f.ts DESC LIMIT $4",
        symbol,
        since,
        until,
        limit,
    )
    return _rows(rows)


@router.get("/fills")
async def fills(
    symbol: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    return await _fills(c, symbol, since, until, limit)


async def _closed(c: Ctx, since: datetime | None) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT symbol, side, size, price, ts FROM fills ORDER BY ts, fill_id"
    )
    cvs: dict[str, tuple[Decimal, bool]] = {}
    for p in await c.st.pool.fetch("SELECT symbol, contract_value, raw FROM products"):
        raw = p["raw"] if isinstance(p["raw"], dict) else {}
        cvs[p["symbol"]] = (
            p["contract_value"] or Decimal(1),
            raw.get("notional_type") == "inverse",
        )
    closed = [cp.as_dict() for cp in closed_positions(_rows(rows), cvs)]
    if since is not None:
        closed = [x for x in closed if x["closed_at"] >= since]
    return sorted(closed, key=lambda x: x["closed_at"], reverse=True)


@router.get("/positions/closed")
async def positions_closed(
    since: datetime | None = None,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    return await _closed(c, since)


@router.get("/pnl")
async def pnl(
    period: Literal["day", "week", "month", "all"] = "day",
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    now = datetime.now(UTC)
    start = {
        "day": now.replace(hour=0, minute=0, second=0, microsecond=0),
        "week": now - timedelta(days=7),
        "month": now - timedelta(days=30),
        "all": datetime(1970, 1, 1, tzinfo=UTC),
    }[period]
    limits = await LimitStore(c.st.pool).load(None)
    asset = limits.pnl_asset
    eq_now, _ = await equity(c.st.pool, asset, now)
    eq_start = await c.st.pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts <= $2"
        " ORDER BY ts DESC LIMIT 1",
        asset,
        start,
    ) or await c.st.pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts >= $2 ORDER BY ts LIMIT 1",
        asset,
        start,
    )
    closed = await _closed(c, start)
    realized = sum((x["realized_pnl"] for x in closed), Decimal(0))
    upnl = await c.st.pool.fetchval("SELECT COALESCE(sum(unrealized_pnl), 0) FROM positions")
    return {
        "period": period,
        "since": start,
        "asset": asset,
        "equity_now": eq_now,
        "equity_start": eq_start,
        "equity_change": None if eq_now is None or eq_start is None else eq_now - eq_start,
        "realized_pnl_gross": realized,
        "unrealized_pnl": upnl,
        "closed_positions": len(closed),
        "wins": sum(1 for x in closed if x["realized_pnl"] > 0),
        "note": "realized PnL is gross of fees and funding; equity change includes both",
    }


@router.get("/audit")
async def audit_log(
    action: str | None = None,
    limit: int = Query(200, ge=1, le=MAX_ROWS),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT id, ts, actor, action, target, before, after, details FROM audit_log"
        " WHERE ($1::text IS NULL OR action LIKE $1 || '%') ORDER BY id DESC LIMIT $2",
        action,
        limit,
    )
    return _rows(rows)


@router.get("/health/agents")
async def agents(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    names = ("market_data", "risk", "execution", "reconciliation", "alerts")
    return {n: await c.st.bus.health(n) for n in names}


@router.get("/export/trades.csv")
async def export_trades(
    since: datetime | None = None,
    until: datetime | None = None,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> StreamingResponse:
    rows = await _fills(c, None, since, until, 100_000)
    await c.audit("api.export_trades", None, rows=len(rows))
    buf = io.StringIO()
    cols = [
        "ts",
        "symbol",
        "side",
        "size",
        "price",
        "role",
        "reason",
        "origin",
        "order_id",
        "client_order_id",
        "fill_id",
    ]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in reversed(rows):
        w.writerow(r)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="trades.csv"'},
    )
