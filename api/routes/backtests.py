"""Backtests from the Strategies page.

A run uses the strategy's saved settings (optionally with overrides from the form, validated
like a save), the 1m candles stored in the database (mark price by default: testnet trade
prices spike; or "bybit": years of Bybit history stored as BYBIT:<symbol> by
engine/scripts/bybit_history.py, checked against Delta's real prices), and runs in a worker
thread in the background; the page polls for the result.
One run at a time per user. Nothing here places orders or calls Delta.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import orjson
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import AppState, Ctx, ctx, jload
from engine.backtest.run import run_backtest
from engine.strategies.mtf import MtfParams
from engine.strategies.registry import InvalidParams
from engine.strategies.registry import schema as strategy_schema
from engine.strategies.registry import validate as validate_params
from engine.strategies.ta import Bar

log = logging.getLogger(__name__)
router = APIRouter(tags=["backtests"])

MIN_BARS = 1440  # one day of 1m candles
MAX_DAYS = 365  # Delta's own stored history
MAX_DAYS_BYBIT = 1095  # three years of 1m bars is ~300 MB in the API process; Bybit has more
STALE_RUN = timedelta(minutes=15)  # a "running" row older than this no longer blocks
_tasks: set[asyncio.Task[None]] = set()  # keep references so runs are not collected


class BacktestBody(BaseModel):
    strategy: str = Field(min_length=1, max_length=40)
    symbol: str | None = Field(default=None, max_length=40)
    days: int = Field(default=90, ge=1, le=MAX_DAYS_BYBIT)
    price: Literal["mark", "traded", "bybit"] = "mark"
    risk_pct: float = Field(default=1.0, gt=0, le=5)
    params: dict[str, str | int | float | bool | list[str] | None] = Field(
        default_factory=dict, max_length=100
    )


def summary(out: dict[str, Any]) -> dict[str, Any]:
    keys = ("trades", "win_rate", "avg_r", "profit_factor", "return_pct", "max_dd_pct")
    return {
        part: {k: out[part][k] for k in keys}
        for part in ("all", "in_sample", "out_of_sample")
        if part in out
    }


def series(symbol: str, price: str) -> tuple[str, bool]:
    """(candles.symbol, is_mark) for a backtest's price choice."""
    if price == "bybit":
        from engine.scripts.bybit_history import PAIRS, proxy

        if symbol not in PAIRS:
            raise ValueError(f"no Bybit history for {symbol} (only {', '.join(PAIRS)})")
        return proxy(symbol), False
    return symbol, price == "mark"


async def load_candles(st: AppState, symbol: str, days: int, mark: bool) -> list[Bar]:
    """1m bars, oldest first, read a month at a time as floats (years of Bybit history would
    otherwise sit in memory as Decimal rows)."""
    end = datetime.now(UTC)
    t = end - timedelta(days=days)
    out: list[Bar] = []
    while t < end:
        nxt = min(t + timedelta(days=30), end)
        rows = await st.pool.fetch(
            "SELECT extract(epoch FROM ts)::bigint AS t, open::float8 AS o, high::float8 AS h,"
            " low::float8 AS l, close::float8 AS c, coalesce(volume, 0)::float8 AS v FROM candles"
            " WHERE symbol = $1 AND resolution = '1m' AND is_mark = $2 AND ts > $3 AND ts <= $4"
            " ORDER BY ts",
            symbol,
            mark,
            t,
            nxt,
        )
        out += [Bar(r["t"], r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows]
        t = nxt
    return out


def contract_value(st: AppState, symbol: str) -> float:
    try:
        cv = st.products.by_symbol(symbol).contract_value
    except Exception:
        return 0.001
    return float(cv) if cv else 0.001


async def _run(st: AppState, bt_id: uuid.UUID, body: BacktestBody, params: dict[str, Any]) -> None:
    symbol = str(params["symbol"])
    try:
        name, mark = series(symbol, body.price)
        bars = await load_candles(st, name, body.days, mark)
        if len(bars) < MIN_BARS:
            how = (
                "load it first: bash scripts/server.sh bybit-load"
                if body.price == "bybit"
                else "backfill history first (README: Market Data agent, backfill_candles with"
                " --mark)"
            )
            raise ValueError(
                f"only {len(bars)} stored 1m {body.price} candles for {symbol} in the last "
                f"{body.days} days; {how}"
            )
        p = MtfParams.from_params(params)
        out = await asyncio.to_thread(
            run_backtest, bars, p, risk_pct=body.risk_pct, contract_value=contract_value(st, symbol)
        )
        out["config"]["price"] = body.price
        out["config"]["symbol"] = symbol
        out["config"]["first_bar"] = bars[0].time
        await st.pool.execute(
            "UPDATE backtests SET status = 'done', summary = $2::jsonb, result = $3::jsonb,"
            " finished_at = now() WHERE id = $1",
            bt_id,
            orjson.dumps(summary(out)).decode(),
            orjson.dumps(out).decode(),
        )
    except Exception as e:
        if not isinstance(e, ValueError):
            log.exception("backtest failed", extra={"backtest": str(bt_id)})
        await st.pool.execute(
            "UPDATE backtests SET status = 'failed', error = $2, finished_at = now() WHERE id = $1",
            bt_id,
            str(e)[:500],
        )


@router.post("/backtests", status_code=202)
async def create_backtest(body: BacktestBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    symbols = c.st.settings.md_symbol_list
    if body.price != "bybit" and body.days > MAX_DAYS:
        raise HTTPException(
            422,
            {"error": "too_long", "detail": f"at most {MAX_DAYS} days on Delta's prices"},
        )
    if strategy_schema(body.strategy, symbols) is None:
        raise HTTPException(
            422, {"error": "no_backtest", "detail": "this strategy has no backtest"}
        )
    row = await c.st.pool.fetchrow("SELECT params FROM strategies WHERE name = $1", body.strategy)
    saved = jload(row["params"]) if row else {}
    over = {**(saved or {}), **body.params}
    if body.symbol:
        over["symbol"] = body.symbol
    try:
        clean = validate_params(body.strategy, over, symbols)
    except InvalidParams as e:
        raise HTTPException(422, {"error": "invalid_params", "detail": str(e)}) from None
    sch = strategy_schema(body.strategy, symbols)
    assert sch is not None
    params = {**sch["defaults"], **clean}
    busy = await c.st.pool.fetchval(
        "SELECT count(*) FROM backtests WHERE user_id = $1 AND status = 'running'"
        " AND created_at > $2",
        c.session.user.id,
        datetime.now(UTC) - STALE_RUN,
    )
    if busy:
        raise HTTPException(409, {"error": "busy", "detail": "a backtest is already running"})
    bt_id = uuid.uuid4()
    request = body.model_dump(exclude={"params"})
    await c.st.pool.execute(
        "INSERT INTO backtests (id, user_id, strategy, request, params, status)"
        " VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, 'running')",
        bt_id,
        c.session.user.id,
        body.strategy,
        orjson.dumps(request).decode(),
        orjson.dumps(params).decode(),
    )
    await c.audit("api.backtest", str(bt_id), strategy=body.strategy, request=request)
    task = asyncio.create_task(_run(c.st, bt_id, body, params))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"id": str(bt_id), "status": "running"}


def _row(r: Any, full: bool) -> dict[str, Any]:
    d = {
        "id": str(r["id"]),
        "strategy": r["strategy"],
        "request": jload(r["request"]),
        "status": r["status"],
        "error": r["error"],
        "summary": jload(r["summary"]),
        "created_at": r["created_at"],
        "finished_at": r["finished_at"],
    }
    if full:
        d["params"] = jload(r["params"])
        d["result"] = jload(r["result"])
    return d


@router.get("/backtests")
async def list_backtests(
    limit: int = Query(20, ge=1, le=100),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT id, strategy, request, status, error, summary, created_at, finished_at"
        " FROM backtests WHERE user_id = $1 ORDER BY created_at DESC LIMIT $2",
        c.session.user.id,
        limit,
    )
    return [_row(r, False) for r in rows]


@router.get("/backtests/{backtest_id}")
async def get_backtest(backtest_id: uuid.UUID, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    r = await c.st.pool.fetchrow(
        "SELECT * FROM backtests WHERE id = $1 AND user_id = $2", backtest_id, c.session.user.id
    )
    if r is None:
        raise HTTPException(404, {"error": "unknown_backtest"})
    return _row(r, True)
