"""Read/write the trading projection (orders, positions, wallet) and build a RiskContext."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common import jsonx
from engine.common.products import Product, ProductCache
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.limits import LimitStore
from engine.common.trading.models import OrderIntent, PlaceParams, Side, Status
from engine.common.trading.risk import MarkView, OpenOrderView, PositionView, RiskContext

OPEN_STATES = ("open", "pending")


def _dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    return Decimal(str(v))


def _int(v: Any) -> int:
    return int(Decimal(str(v))) if v not in (None, "") else 0


def ts_us(v: Any) -> int:
    """Exchange timestamp to epoch microseconds. Delta's docs show order timestamps as µs
    strings, but the live demo API returns ISO 8601 (e.g. "2026-12-10T12:34:31Z"); accept
    both. Unparseable -> now, so a newer update is never blocked by a bad timestamp."""
    if v is None or v == "":
        return int(time.time() * 1_000_000)
    if isinstance(v, int | float):
        return int(v)
    sv = str(v).strip()
    if sv.isdigit():
        return int(sv)
    try:
        dt = datetime.fromisoformat(sv.replace("Z", "+00:00"))
    except ValueError:
        return int(time.time() * 1_000_000)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (dt - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)


def _j(v: Any) -> str:
    return jsonx.dumps(v, default=str).decode()


# --------------------------------------------------------------------------- writes


async def upsert_order(
    conn: asyncpg.Pool | asyncpg.Connection,
    o: dict[str, Any],
    *,
    origin: str | None = None,
    intent_id: Any = None,
) -> None:
    """Upsert an order from a REST response or WS update. Older exchange versions never
    overwrite newer ones (WS and REST can arrive in either order)."""
    symbol = o.get("product_symbol") or o.get("symbol") or ""
    await conn.execute(
        """
        INSERT INTO orders (id, client_order_id, intent_id, origin, symbol, product_id, side,
            order_type, stop_order_type, size, unfilled_size, limit_price, stop_price,
            average_fill_price, state, reduce_only, post_only, time_in_force, bracket_order,
            cancellation_reason, raw, exch_updated_us, updated_at)
        VALUES ($1,$2,$3,COALESCE($4,'external'),$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,
            $17,$18,$19,$20,$21::jsonb,$22,now())
        ON CONFLICT (id) DO UPDATE SET
            client_order_id = COALESCE(EXCLUDED.client_order_id, orders.client_order_id),
            intent_id = COALESCE(orders.intent_id, EXCLUDED.intent_id),
            origin = CASE WHEN orders.origin = 'external' AND $4 IS NOT NULL
                          THEN EXCLUDED.origin ELSE orders.origin END,
            size = EXCLUDED.size, unfilled_size = EXCLUDED.unfilled_size,
            limit_price = EXCLUDED.limit_price, stop_price = EXCLUDED.stop_price,
            average_fill_price = EXCLUDED.average_fill_price, state = EXCLUDED.state,
            cancellation_reason = EXCLUDED.cancellation_reason, raw = EXCLUDED.raw,
            exch_updated_us = EXCLUDED.exch_updated_us, updated_at = now()
        WHERE EXCLUDED.exch_updated_us >= orders.exch_updated_us
        """,
        int(o["id"]),
        o.get("client_order_id"),
        intent_id,
        origin,
        symbol,
        o.get("product_id"),
        o.get("side", ""),
        o.get("order_type", ""),
        o.get("stop_order_type"),
        _dec(o.get("size")) or 0,
        _dec(o.get("unfilled_size")),
        _dec(o.get("limit_price")),
        _dec(o.get("stop_price")),
        _dec(o.get("average_fill_price")),
        o.get("state", "open"),
        o.get("reduce_only"),
        o.get("post_only"),
        o.get("time_in_force"),
        o.get("bracket_order"),
        o.get("cancellation_reason"),
        _j(o),
        ts_us(o.get("updated_at") or o.get("created_at")),
    )


async def mark_orders_missing_closed(
    conn: asyncpg.Pool | asyncpg.Connection, open_ids: set[int]
) -> int:
    """After a full REST snapshot of open orders: anything we think is open but the exchange
    no longer lists is closed (filled or cancelled)."""
    res: str = await conn.execute(
        "UPDATE orders SET state = 'closed', updated_at = now()"
        " WHERE state = ANY($1::text[]) AND NOT (id = ANY($2::bigint[]))",
        list(OPEN_STATES),
        list(open_ids),
    )
    return int(res.split()[-1])


async def replace_positions(
    conn: asyncpg.Pool | asyncpg.Connection, rows: list[dict[str, Any]]
) -> None:
    """Replace the positions table with an authoritative REST snapshot."""
    async with _tx(conn) as c:
        await c.execute("DELETE FROM positions")
        for p in rows:
            size = _int(p.get("size"))
            if size == 0:
                continue
            await c.execute(
                "INSERT INTO positions (symbol, product_id, size, entry_price, liquidation_price,"
                " margin, mark_price, unrealized_pnl, realized_pnl, raw)"
                " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10::jsonb)",
                p.get("product_symbol") or p.get("symbol"),
                p.get("product_id"),
                size,
                _dec(p.get("entry_price")),
                _dec(p.get("liquidation_price")),
                _dec(p.get("margin")),
                _dec(p.get("mark_price")),
                _dec(p.get("unrealized_pnl")),
                _dec(p.get("realized_pnl")),
                _j(p),
            )


async def add_wallet_snapshot(
    conn: asyncpg.Pool | asyncpg.Connection,
    balances: list[dict[str, Any]],
    upnl_by_asset: dict[str, Decimal] | None = None,
) -> None:
    """Store wallet balances. Delta's wallet `balance` excludes open-position PnL (docs:
    GET /wallet/balances), so equity = balance + unrealized PnL of positions settled in
    that asset (`upnl_by_asset`, computed from REST positions)."""
    now = datetime.now(UTC)
    upnl_by_asset = upnl_by_asset or {}
    for b in balances:
        asset = b.get("asset_symbol") or (b.get("asset") or {}).get("symbol")
        if not asset:
            continue
        balance = _dec(b.get("balance"))
        upnl = upnl_by_asset.get(asset, Decimal(0))
        equity = None if balance is None else balance + upnl
        await conn.execute(
            "INSERT INTO wallet_snapshots (ts, asset, balance, available, unrealized_pnl,"
            " equity, raw) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb) ON CONFLICT DO NOTHING",
            now,
            asset,
            balance,
            _dec(b.get("available_balance")),
            upnl,
            equity,
            _j(b),
        )


async def add_fill(conn: asyncpg.Pool | asyncpg.Connection, f: dict[str, Any]) -> None:
    await conn.execute(
        "INSERT INTO fills (fill_id, order_id, client_order_id, origin, symbol, side, size,"
        " price, role, reason, position_after, ts) VALUES"
        " ($1,$2,$3,(SELECT origin FROM orders WHERE id = $2),$4,$5,$6,$7,$8,$9,$10,$11)"
        " ON CONFLICT (fill_id) DO NOTHING",
        str(f["fill_id"]),
        f.get("order_id"),
        f.get("client_order_id"),
        f["symbol"],
        f["side"],
        _dec(f["size"]),
        _dec(f["price"]),
        f.get("role"),
        f.get("reason"),
        _dec(f.get("position_after")),
        f["ts"],
    )


class _tx:
    """Run in a transaction whether given a pool or a connection."""

    def __init__(self, conn: asyncpg.Pool | asyncpg.Connection) -> None:
        self.src = conn
        self._acq: Any = None
        self._tr: Any = None

    async def __aenter__(self) -> asyncpg.Connection:
        if isinstance(self.src, asyncpg.Pool):
            self._acq = self.src.acquire()
            conn = await self._acq.__aenter__()
        else:
            conn = self.src
        self._tr = conn.transaction()
        await self._tr.__aenter__()
        return conn

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._tr.__aexit__(*exc)
        finally:
            if self._acq is not None:
                await self._acq.__aexit__(*exc)


def upnl_by_settling_asset(
    positions: list[dict[str, Any]], default_asset: str = "USD"
) -> dict[str, Decimal]:
    """Sum unrealized PnL per settling asset from GET /v2/positions/margined rows."""
    out: dict[str, Decimal] = {}
    for p in positions:
        upnl = _dec(p.get("unrealized_pnl"))
        if upnl is None:
            continue
        product = p.get("product") or {}
        settling = product.get("settling_asset") or {}
        asset = settling.get("symbol") if isinstance(settling, dict) else None
        asset = asset or default_asset
        out[asset] = out.get(asset, Decimal(0)) + upnl
    return out


# --------------------------------------------------------------------------- reads


async def latest_mark(pool: asyncpg.Pool, symbol: str, now: datetime) -> MarkView | None:
    r = await pool.fetchrow(
        "SELECT price, ts FROM mark_prices WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", symbol
    )
    if r is None:
        return None
    return MarkView(Decimal(r["price"]), max(0.0, (now - r["ts"]).total_seconds()))


async def open_orders(pool: asyncpg.Pool) -> list[OpenOrderView]:
    rows = await pool.fetch(
        "SELECT id, symbol, side, COALESCE(unfilled_size, size) AS unfilled, limit_price,"
        " stop_price, COALESCE(reduce_only, false) AS reduce_only FROM orders"
        " WHERE state = ANY($1::text[])",
        list(OPEN_STATES),
    )
    out = [
        OpenOrderView(
            r["id"],
            r["symbol"],
            Side(r["side"]),
            int(r["unfilled"]),
            r["limit_price"],
            r["stop_price"],
            r["reduce_only"],
        )
        for r in rows
        if r["side"] in ("buy", "sell")
    ]
    return out


def _in_flight(records: list[Any]) -> list[OpenOrderView]:
    """Approved place intents not yet on the exchange still count against limits, so two
    quick intents cannot both squeeze under a limit."""
    out = []
    for n, rec in enumerate(records, start=1):
        i: OrderIntent = rec.intent
        p = PlaceParams.model_validate(i.params)
        out.append(
            OpenOrderView(
                -n, i.symbol or "", p.side, p.size, p.limit_price, p.stop_price, p.reduce_only
            )
        )
    return out


async def positions(pool: asyncpg.Pool) -> dict[str, PositionView]:
    rows = await pool.fetch(
        "SELECT symbol, size, liquidation_price, entry_price FROM positions WHERE size <> 0"
    )
    stops: dict[str, list[Decimal]] = {}
    for o in await pool.fetch(
        "SELECT symbol, stop_price FROM orders WHERE state = ANY($1::text[])"
        " AND stop_order_type = 'stop_loss_order' AND stop_price IS NOT NULL",
        list(OPEN_STATES),
    ):
        stops.setdefault(o["symbol"], []).append(Decimal(o["stop_price"]))
    out = {}
    for r in rows:
        size = int(r["size"])
        mine = stops.get(r["symbol"], [])
        # the farthest stop on the loss side (the most it can lose)
        stop = (min(mine) if size > 0 else max(mine)) if mine else None
        out[r["symbol"]] = PositionView(
            r["symbol"], size, r["liquidation_price"], r["entry_price"], stop
        )
    return out


async def equity(pool: asyncpg.Pool, asset: str, now: datetime) -> tuple[Decimal | None, ...]:
    """(equity now, equity at the start of the UTC day). Start-of-day is the last snapshot
    before midnight, or the first one after it if the system started today."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    now_eq = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 ORDER BY ts DESC LIMIT 1", asset
    )
    start = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts < $2 ORDER BY ts DESC LIMIT 1",
        asset,
        day,
    )
    if start is None:
        start = await pool.fetchval(
            "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts >= $2 ORDER BY ts LIMIT 1",
            asset,
            day,
        )
    return now_eq, start


async def opened_outside(pool: asyncpg.Pool | asyncpg.Connection, symbol: str, side: int) -> bool:
    """The position (side +1 long / -1 short) was opened outside this app: its newest entry
    order (not a stop, not reduce-only, at least partly filled) came from Delta's own site or
    app (origin 'external'), or no entry order is known at all."""
    origin = await pool.fetchval(
        "SELECT origin FROM orders WHERE symbol = $1 AND side = $2 AND stop_order_type IS NULL"
        " AND NOT coalesce(reduce_only, false) AND coalesce(unfilled_size, 0) < size"
        " ORDER BY created_at DESC LIMIT 1",
        symbol,
        "buy" if side > 0 else "sell",
    )
    return origin is None or origin == "external"


async def load_risk_context(
    pool: asyncpg.Pool,
    products: ProductCache,
    symbol: str | None,
    *,
    now: datetime | None = None,
    exclude_intent: Any = None,
) -> RiskContext:
    now = now or datetime.now(UTC)
    limits_store = LimitStore(pool)
    limits = await limits_store.load(None)
    kill = await get_kill_state(pool)
    pos = await positions(pool)
    orders = await open_orders(pool)
    intents = IntentStore(pool)
    flying = [
        r
        for r in await intents.in_status(Status.APPROVED, Status.SUBMITTING)
        if r.intent.action.value == "place" and r.intent.id != exclude_intent
    ]
    orders += _in_flight(flying)
    syms = set(pos) | {o.symbol for o in orders} | ({symbol} if symbol else set())
    prods: dict[str, Product] = {}
    marks: dict[str, MarkView] = {}
    for s in syms:
        try:
            prods[s] = products.by_symbol(s)
        except KeyError:
            continue
        m = await latest_mark(pool, s, now)
        if m is not None:
            marks[s] = m
    eq_now, eq_start = await equity(pool, limits.pnl_asset, now)
    snap_at = await pool.fetchval(
        "SELECT max(ts) FROM wallet_snapshots WHERE asset = $1", limits.pnl_asset
    )
    by_symbol = {symbol: await limits_store.load(symbol)} if symbol else {}
    return RiskContext(
        kill_active=kill.active,
        products=prods,
        marks=marks,
        positions=pos,
        open_orders=orders,
        equity_now=eq_now,
        equity_day_start=eq_start,
        orders_last_minute=await intents.count_since(now - timedelta(minutes=1)),
        limits=limits,
        limits_by_symbol=by_symbol,
        account_age_s=(now - snap_at).total_seconds() if snap_at else None,
    )
