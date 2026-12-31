"""Market views for the UI: tradable products, quotes, candles, and UI config.

Product field units (verified in the Delta docs): `initial_margin` / `maintenance_margin` are
percent strings ("0.5" = 0.5 %); `maker_commission_rate` / `taker_commission_rate` are fractions
("0.0005" = 0.05 %). Everything is read from the products table `raw` JSON stored by the
market data agent; the API never calls Delta.
"""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.common.fx import usd_inr
from engine.common.products import Product, UnknownProductError
from engine.common.trading.limits import LimitStore

router = APIRouter(tags=["market"])

DEFAULT_CONTRACT_TYPES = "perpetual_futures,futures"
# Chart timeframes in minutes. Ones not stored by the market data agent are built from the
# largest stored resolution that divides them (e.g. 7m from 1m, 2h from 1h). Bars are aligned
# to midnight UTC, as TradingView aligns intraday bars on 24/7 markets: a 7m bar starts at
# 00:00 every day and the last one of the day is shorter.
CHART_RESOLUTIONS: dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "7m": 7,
    "10m": 10,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "2h": 120,
    "4h": 240,
    "1d": 1440,
}
RESOLUTIONS = tuple(CHART_RESOLUTIONS)
MAX_SOURCE_ROWS = 150_000


def dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def product_view(raw: dict[str, Any], streamed: set[str]) -> dict[str, Any]:
    im, mm = dec(raw.get("initial_margin")), dec(raw.get("maintenance_margin"))
    settling = raw.get("settling_asset") or {}
    quoting = raw.get("quoting_asset") or {}
    return {
        "id": raw.get("id"),
        "symbol": raw.get("symbol"),
        "description": raw.get("description"),
        "contract_type": raw.get("contract_type"),
        "state": raw.get("state"),
        "trading_status": raw.get("trading_status"),
        "notional_type": raw.get("notional_type") or "vanilla",
        "tick_size": dec(raw.get("tick_size")),
        "contract_value": dec(raw.get("contract_value")),
        "contract_unit_currency": raw.get("contract_unit_currency"),
        "initial_margin_pct": im,
        "maintenance_margin_pct": mm,
        "max_leverage": (Decimal(100) / im).quantize(Decimal("0.01")) if im else None,
        "maker_commission_rate": dec(raw.get("maker_commission_rate")),
        "taker_commission_rate": dec(raw.get("taker_commission_rate")),
        "default_leverage": dec(raw.get("default_leverage")),
        "position_size_limit": raw.get("position_size_limit"),
        "settling_asset": settling.get("symbol") if isinstance(settling, dict) else None,
        "quoting_asset": quoting.get("symbol") if isinstance(quoting, dict) else None,
        "streamed": raw.get("symbol") in streamed,
    }


async def get_product(c: Ctx, symbol: str) -> Product:
    try:
        return c.st.products.by_symbol(symbol)
    except UnknownProductError:
        await c.st.refresh_products()
        try:
            return c.st.products.by_symbol(symbol)
        except UnknownProductError:
            raise HTTPException(422, {"error": "unknown_symbol", "detail": symbol}) from None


async def current_leverage(c: Ctx, product: Product) -> tuple[Decimal | None, str]:
    """The last leverage this platform set for the symbol (a `done` set_leverage intent), else
    the product default. Delta keeps leverage per product; changes made on Delta's own site
    are not visible here, so the source is reported with the value."""
    v = await c.st.pool.fetchval(
        "SELECT params->>'leverage' FROM order_intents WHERE action = 'set_leverage'"
        " AND symbol = $1 AND status = 'done' ORDER BY updated_at DESC LIMIT 1",
        product.symbol,
    )
    if v is not None:
        return Decimal(v), "set here"
    d = dec((product.model_extra or {}).get("default_leverage"))
    return d, ("product default" if d is not None else "unknown")


@router.get("/app-config")
async def app_config(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    s = c.st.settings
    return {
        "env": s.delta_env.value,
        "symbols": s.md_symbol_list,
        "resolutions": [r for r in CHART_RESOLUTIONS if base_resolution(r, s.md_resolution_list)],
        "stored_resolutions": s.md_resolution_list,
        "mark_candles": s.md_mark_candles,
        "stepup_order_notional": s.api_stepup_order_notional,
        "stepup_min": s.api_stepup_min,
        "session_idle_min": s.api_session_idle_min,
        "order_rate_per_min": s.api_order_rate_per_min,
        "web_push": bool(s.vapid_public_key),
        "usd_inr": await usd_inr(c.st.pool),
    }


class UsdInrBody(BaseModel):
    usd_inr: Decimal | None = Field(default=None, gt=0, lt=1000)


@router.put("/display/usd-inr")
async def set_usd_inr(body: UsdInrBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The USD -> INR rate for showing rupees next to dollar amounts (display only)."""
    before = await usd_inr(c.st.pool)
    await c.st.pool.execute(
        "INSERT INTO display_settings (id, usd_inr, updated_by, updated_at)"
        " VALUES (1, $1, $2, now()) ON CONFLICT (id) DO UPDATE"
        " SET usd_inr = $1, updated_by = $2, updated_at = now()",
        body.usd_inr,
        c.actor,
    )
    await c.audit("display.usd_inr", None, before=str(before), after=str(body.usd_inr))
    return {"usd_inr": body.usd_inr}


@router.get("/market/products")
async def products(
    contract_types: str = Query(DEFAULT_CONTRACT_TYPES, max_length=200),
    include_inactive: bool = False,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    """Tradable products; symbols with recorded market data (MD_SYMBOLS) first. Only those can
    pass Risk, which needs a fresh mark price."""
    types = [t.strip() for t in contract_types.split(",") if t.strip()]
    rows = await c.st.pool.fetch(
        "SELECT raw FROM products WHERE ($1::text[] IS NULL OR contract_type = ANY($1))"
        " AND ($2 OR state = 'live') ORDER BY symbol",
        types or None,
        include_inactive,
    )
    streamed = set(c.st.settings.md_symbol_list)
    out = [product_view(jload(r["raw"]) or {}, streamed) for r in rows]
    return sorted(out, key=lambda p: (not p["streamed"], p["symbol"] or ""))


@router.get("/market/quote/{symbol}")
async def quote(symbol: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    product = await get_product(c, symbol)
    pool = c.st.pool
    now = datetime.now(UTC)
    mark = await pool.fetchrow(
        "SELECT price, ts FROM mark_prices WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", symbol
    )
    mark_24h = await pool.fetchval(
        "SELECT price FROM mark_prices WHERE symbol = $1 AND ts <= $2 ORDER BY ts DESC LIMIT 1",
        symbol,
        now - timedelta(hours=24),
    )
    last = await pool.fetchrow(
        "SELECT price, size, ts FROM ticks WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", symbol
    )
    day = await pool.fetchrow(
        "SELECT max(price) AS high, min(price) AS low FROM mark_prices"
        " WHERE symbol = $1 AND ts > $2",
        symbol,
        now - timedelta(hours=24),
    )
    volume_24h = await pool.fetchval(
        "SELECT sum(size) FROM ticks WHERE symbol = $1 AND ts > $2",
        symbol,
        now - timedelta(hours=24),
    )
    book = await pool.fetchrow(
        "SELECT bids, asks, ts FROM orderbook_snapshots WHERE symbol = $1 ORDER BY ts DESC LIMIT 1",
        symbol,
    )
    funding = await pool.fetchrow(
        "SELECT rate, next_funding_at, ts FROM funding_rates WHERE symbol = $1"
        " ORDER BY ts DESC LIMIT 1",
        symbol,
    )
    lev, lev_source = await current_leverage(c, product)
    extra = product.model_extra or {}
    settling = extra.get("settling_asset") or {}
    asset = settling.get("symbol") if isinstance(settling, dict) else None
    wallet = (
        await pool.fetchrow(
            "SELECT available, equity, ts FROM wallet_snapshots WHERE asset = $1"
            " ORDER BY ts DESC LIMIT 1",
            asset,
        )
        if asset
        else None
    )
    risk_max_lev = (await LimitStore(pool).load(symbol)).max_leverage

    def top(levels: Any, best: Any) -> Decimal | None:
        """Best price of one side (highest bid / lowest ask), whatever the stored order."""
        try:
            prices = [Decimal(str(lv[0])) for lv in jload(levels) or []]
        except (IndexError, KeyError, TypeError, InvalidOperation):
            return None
        return best(prices) if prices else None

    bid = top(book["bids"], max) if book else None
    ask = top(book["asks"], min) if book else None
    if bid is not None and ask is not None and bid >= ask:
        bid = ask = None  # a crossed book cannot be real: show nothing rather than nonsense

    change = None
    if mark is not None and mark_24h:
        change = (mark["price"] - mark_24h) / mark_24h * 100
    return {
        "symbol": symbol,
        "mark_price": mark["price"] if mark else None,
        "mark_ts": mark["ts"] if mark else None,
        "mark_age_s": (now - mark["ts"]).total_seconds() if mark else None,
        "last_price": last["price"] if last else None,
        "last_ts": last["ts"] if last else None,
        "best_bid": bid,
        "best_ask": ask,
        "book_ts": book["ts"] if book else None,
        "funding_rate": funding["rate"] if funding else None,
        "next_funding_at": funding["next_funding_at"] if funding else None,
        "change_24h_pct": change,
        "high_24h": day["high"] if day else None,
        "low_24h": day["low"] if day else None,
        "volume_24h": volume_24h,  # contracts traded publicly (recorded ticks)
        "leverage": lev,
        "leverage_source": lev_source,
        "risk_max_leverage": risk_max_lev,  # this platform's Risk limit (may be below Delta's)
        "settling_asset": asset,
        "available_margin": wallet["available"] if wallet else None,
        "equity": wallet["equity"] if wallet else None,
        "wallet_ts": wallet["ts"] if wallet else None,
    }


def base_resolution(res: str, stored: list[str]) -> str | None:
    """The stored resolution a chart timeframe is read or built from (None: not available)."""
    if res in stored:
        return res
    want = CHART_RESOLUTIONS.get(res)
    if want is None:
        return None
    fits = [(CHART_RESOLUTIONS[r], r) for r in stored if r in CHART_RESOLUTIONS]
    fits = [(m, r) for m, r in fits if want % m == 0 and m < want]
    return max(fits)[1] if fits else None


def bucket_start(ts: datetime, minutes: int) -> datetime:
    """Start of the `minutes` bar containing ts, counted from midnight UTC."""
    day = ts.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    since = int((ts - day).total_seconds() // 60)
    return day + timedelta(minutes=(since // minutes) * minutes)


def _candle(r: Any) -> dict[str, Any]:
    return {
        "time": int(r["ts"].timestamp()),
        "open": r["open"],
        "high": r["high"],
        "low": r["low"],
        "close": r["close"],
        "volume": r["volume"],
    }


def aggregate(rows: list[Any], minutes: int) -> list[dict[str, Any]]:
    """Merge base candles (oldest first) into `minutes` bars."""
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    cur_start: datetime | None = None
    for r in rows:
        start = bucket_start(r["ts"], minutes)
        if cur is None or start != cur_start:
            if cur is not None:
                out.append(cur)
            cur_start = start
            cur = {
                "time": int(start.timestamp()),
                "open": r["open"],
                "high": r["high"],
                "low": r["low"],
                "close": r["close"],
                "volume": r["volume"],
            }
            continue
        cur["high"] = max(cur["high"], r["high"])
        cur["low"] = min(cur["low"], r["low"])
        cur["close"] = r["close"]
        if r["volume"] is not None:
            cur["volume"] = (cur["volume"] or Decimal(0)) + r["volume"]
    if cur is not None:
        out.append(cur)
    return out


@router.get("/market/candles")
async def candles(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=40),
    resolution: str = Query("1m"),
    limit: int = Query(500, ge=1, le=5000),
    mark: bool = False,
    before: datetime | None = None,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> Any:
    """Candles oldest first; `time` is the bar start in epoch seconds. Timeframes the market
    data agent does not store are built from a stored one (see CHART_RESOLUTIONS). Sent
    gzipped when the browser accepts it: 3 000 bars are ~300 KB of JSON, ~50 KB zipped."""
    bars = await _candles(symbol, resolution, limit, mark, before, c)
    body = json.dumps(jsonable_encoder(bars), separators=(",", ":")).encode()
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(
            gzip.compress(body, compresslevel=5),
            media_type="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return Response(body, media_type="application/json")


async def _candles(
    symbol: str, resolution: str, limit: int, mark: bool, before: datetime | None, c: Ctx
) -> list[dict[str, Any]]:
    base = base_resolution(resolution, c.st.settings.md_resolution_list)
    if base is None:
        raise HTTPException(
            422,
            {
                "error": "bad_resolution",
                "detail": [
                    r
                    for r in CHART_RESOLUTIONS
                    if base_resolution(r, c.st.settings.md_resolution_list)
                ],
            },
        )
    sql = (
        "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1"
        " AND resolution = $2 AND is_mark = $3 AND ($4::timestamptz IS NULL OR ts < $4)"
        " ORDER BY ts DESC LIMIT $5"
    )
    if base == resolution:
        rows = await c.st.pool.fetch(sql, symbol, resolution, mark, before, limit)
        return [_candle(r) for r in reversed(rows)]
    minutes = CHART_RESOLUTIONS[resolution]
    ratio = minutes // CHART_RESOLUTIONS[base]
    want = min(limit * ratio + ratio, MAX_SOURCE_ROWS)
    if before is not None:
        before = bucket_start(before, minutes)
    # built in the database (bars restart at midnight UTC, as bucket_start): ~limit rows come
    # back instead of limit x ratio (21 000 1m candles for 3 000 7m bars), so a timeframe
    # switch is quick
    agg = (
        f"WITH src AS ({sql}), d AS (SELECT *, date_trunc('day', ts AT TIME ZONE 'UTC')"  # noqa: S608
        " AT TIME ZONE 'UTC' AS day FROM src)"
        " SELECT day + make_interval(mins => (floor(extract(epoch FROM ts - day) / 60 / $6)"
        " * $6)::int) AS start, (array_agg(open ORDER BY ts))[1] AS open, max(high) AS high,"
        " min(low) AS low, (array_agg(close ORDER BY ts DESC))[1] AS close,"
        " sum(volume) AS volume, count(*) AS n FROM d GROUP BY 1 ORDER BY 1"
    )
    rows = await c.st.pool.fetch(agg, symbol, base, mark, before, want, minutes)
    bars = [
        {"time": int(r["start"].timestamp()), "open": r["open"], "high": r["high"],
         "low": r["low"], "close": r["close"], "volume": r["volume"]}
        for r in rows
    ]  # fmt: skip
    if sum(r["n"] for r in rows) == want and bars:
        bars = bars[1:]  # the oldest bar may be cut by the row limit
    return bars[-limit:]


@router.get("/market/book/{symbol}")
async def book(
    symbol: str,
    depth: int = Query(10, ge=1, le=50),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The latest stored order book snapshot (the market data agent saves one every
    MD_BOOK_SNAPSHOT_INTERVAL_S, default 10 s): best levels first, [price, size]."""
    r = await c.st.pool.fetchrow(
        "SELECT bids, asks, ts FROM orderbook_snapshots WHERE symbol = $1 ORDER BY ts DESC LIMIT 1",
        symbol,
    )
    if r is None:
        return {"symbol": symbol, "ts": None, "bids": [], "asks": []}
    return {
        "symbol": symbol,
        "ts": r["ts"],
        "bids": (jload(r["bids"]) or [])[:depth],
        "asks": (jload(r["asks"]) or [])[:depth],
    }


@router.get("/market/trades/{symbol}")
async def recent_trades(
    symbol: str,
    limit: int = Query(20, ge=1, le=100),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    """Latest public trades recorded by the market data agent, newest first. `side` is the
    aggressor: "buy" when the buyer was the taker."""
    rows = await c.st.pool.fetch(
        "SELECT ts, price, size, buyer_role FROM ticks WHERE symbol = $1 ORDER BY ts DESC LIMIT $2",
        symbol,
        limit,
    )
    return [
        {
            "ts": r["ts"],
            "price": r["price"],
            "size": r["size"],
            "side": "buy" if r["buyer_role"] == "taker" else "sell",
        }
        for r in rows
    ]


@router.get("/market/bigflow")
async def bigflow_route(
    symbol: str = Query("BTCUSD", max_length=20, pattern=r"^[A-Za-z0-9_]+$"),
    hours: float = Query(24, gt=0, le=72),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Big buyers and sellers (engine/analysis/bigflow.py): order book walls (big resting
    orders, live and recently pulled) and big trades (market orders far above the usual size),
    for the chart's "Big orders" layer."""
    from engine.analysis.bigflow import bigflow

    return await bigflow(c.st.pool, symbol.upper(), hours=hours)


@router.get("/market/story")
async def story_route(
    symbol: str = Query("BTCUSD", max_length=20, pattern=r"^[A-Za-z0-9_]+$"),
    minutes: int = Query(15, ge=1, le=1440),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """What's happening on the chart in plain words, from rules only (no AI, free): trend,
    momentum, structure, big trades and walls, and a bottom line (engine/analysis/story.py)."""
    from engine.analysis.story import story

    return await story(c.st.pool, symbol.upper(), minutes)


@router.get("/market/smc")
async def smc_route(
    symbol: str = Query("BTCUSD", max_length=20),
    minutes: int = Query(15, ge=1, le=240),
    days: float = Query(3, gt=0, le=30),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Smart money concepts on `minutes` candles: structure breaks (BOS / CHoCH), open fair value
    gaps, liquidity sweeps, premium / discount and buy / sell signals with stop and 2R / 4R
    targets: ideas for manual orders (engine/analysis/smc.py)."""
    from engine.analysis.smc import smc
    from engine.jarvis import lab

    sym = symbol.upper()
    res = await smc(c.st.pool, sym, minutes, days)
    # how these signals have done: the newest backtest and the live paper trades
    return {**res, "record": await lab.smc_record(c.st.pool, sym, minutes)}


@router.get("/market/patterns")
async def patterns_route(
    symbol: str = Query("BTCUSD", max_length=20),
    resolution: str = Query("15m", max_length=4),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Major reversal patterns on one timeframe, from closed candles, each with its state and its
    record on old prices: information, not signals (engine/analysis/chartpatterns.py)."""
    from engine.analysis import chartpatterns

    minutes = CHART_RESOLUTIONS.get(resolution)
    if minutes is None:
        raise HTTPException(422, {"error": "bad_resolution", "detail": list(CHART_RESOLUTIONS)})
    return await chartpatterns.board(c.st.pool, symbol.upper(), minutes)


@router.get("/market/strong-signals")
async def strong_signals_route(
    symbol: str = Query("BTCUSD", max_length=20),
    days: int = Query(60, ge=1, le=365),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """STRONG and calm-month signals with entry, stop and exit, what is running now (BUY / SELL /
    WAIT) and whether the month is calm (engine/analysis/strongsignals.py)."""
    from engine.analysis import strongsignals

    return await strongsignals.board(c.st.pool, symbol.upper(), days)


class ConfirmBody(BaseModel):
    rsi: float = Field(ge=50, le=80)
    candles: int = Field(ge=5, le=200)


@router.get("/market/confirm")
async def confirm_route(
    symbol: str = Query("BTCUSD", max_length=20),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The confirmation test (engine/analysis/confirm.py): paper only, beside STRONG."""
    from engine.analysis import confirm

    return await confirm.board(c.st.pool, symbol.upper())


@router.put("/market/confirm-settings")
async def confirm_settings_route(body: ConfirmBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The RSI level and candle limit of the next WATCH. Paper only: no step-up."""
    from engine.analysis import confirm

    before = await confirm.settings(c.st.pool)
    await confirm.set_settings(c.st.pool, body.rsi, body.candles, c.actor)
    after = await confirm.settings(c.st.pool)
    await c.audit("confirm.settings", None, before=before, after=after)
    return after


@router.get("/market/trade-box")
async def trade_box_route(
    symbol: str = Query("BTCUSD", max_length=20),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The newest STRONG or PROBABLE buy or sell still running, for the green and red box on the
    chart; `box` is null when none runs (engine/analysis/tradebox.py)."""
    from engine.analysis import tradebox

    sym = symbol.upper()
    return {"symbol": sym, "box": await tradebox.box(c.st.pool, sym)}


@router.get("/market/ob-signals")
async def ob_signals_route(
    symbol: str = Query("BTCUSD", max_length=20),
    minutes: int = Query(7, ge=1, le=60),
    days: float = Query(5, gt=0, le=30),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """OB zones buy / sell signals on `minutes` candles with stop and 2R / 4R targets, the 4h
    trend and the 3-day value area: ideas for manual orders (engine/analysis/obsignals.py)."""
    from engine.analysis.obsignals import ob_signals

    return await ob_signals(c.st.pool, symbol.upper(), minutes, days)
