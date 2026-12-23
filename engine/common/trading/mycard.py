"""Your own report card and the bots' edge check, read from the database: the API
(api/routes/stats.py) and Jarvis (engine/jarvis/tools.py) both use these."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.edge import RECENT, edge_report
from engine.common.trading.limits import LimitStore
from engine.common.trading.pnl import closed_positions
from engine.common.trading.report import (
    as_ist,
    entry_slip_bps,
    exit_slip_bps,
    is_own,
    report_card,
)
from engine.strategies.mtf import htf_trend_series
from engine.strategies.registry import OB_ZONES_7M_DEFAULTS
from engine.strategies.ta import Bar

D = Decimal


def jload(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


async def _products(pool: Any) -> dict[str, dict[str, Any]]:
    out = {}
    for p in await pool.fetch("SELECT symbol, contract_value, raw FROM products"):
        raw = jload(p["raw"]) or {}
        out[p["symbol"]] = {
            "cv": p["contract_value"] or D(1),
            "inverse": raw.get("notional_type") == "inverse",
            "maker": D(str(raw.get("maker_commission_rate") or "0.0002")),
            "taker": D(str(raw.get("taker_commission_rate") or "0.0005")),
        }
    return out


async def _trend_series(pool: Any, symbol: str, since: datetime) -> list[tuple[int, int]]:
    """(4h bar close time, trend -1/0/1) with the autopilot's 4h rule (EMA 50/200)."""
    p = OB_ZONES_7M_DEFAULTS
    rows = await pool.fetch(
        "SELECT date_bin(make_interval(mins => $3), ts, TIMESTAMPTZ '2000-01-01 00:00Z') AS b,"
        " (array_agg(open ORDER BY ts))[1] AS o, max(high) AS h, min(low) AS l,"
        " (array_agg(close ORDER BY ts DESC))[1] AS c FROM candles"
        " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark AND ts >= $2"
        " GROUP BY b ORDER BY b",
        symbol,
        since - timedelta(minutes=p.htf_minutes * 220),  # warm-up for the slow EMA
        p.htf_minutes,
    )
    bars = [Bar(int(r["b"].timestamp()), float(r["o"]), float(r["h"]), float(r["l"]),
                float(r["c"]), 0.0) for r in rows]  # fmt: skip
    trend = htf_trend_series(bars, p) if bars else []
    return [(b.time + p.htf_minutes * 60, t) for b, t in zip(bars, trend, strict=True)]


def _trend_at(series: list[tuple[int, int]], ts: datetime) -> int | None:
    known = [t for close, t in series if close <= ts.timestamp()]
    return known[-1] if known else None


async def _plan(pool: Any, coid: str | None) -> dict[str, Any] | None:
    """The intent behind the opening order: planned price (limit, else the mark when you sent
    it) and the stop-loss it carried."""
    if not coid:
        return None
    row = await pool.fetchrow(
        "SELECT symbol, params, created_at FROM order_intents WHERE client_order_id = $1", coid
    )
    if row is None:
        return None
    params = jload(row["params"]) or {}
    planned = params.get("limit_price") or params.get("stop_price")
    if planned is None:
        planned = await pool.fetchval(
            "SELECT price FROM mark_prices WHERE symbol = $1 AND ts <= $2 ORDER BY ts DESC LIMIT 1",
            row["symbol"],
            row["created_at"],
        )
    return {
        "planned": D(str(planned)) if planned is not None else None,
        "stop": D(str(params["bracket_stop_loss_price"]))
        if params.get("bracket_stop_loss_price")
        else None,
        "kind": params.get("kind", "limit"),
    }


async def my_card(pool: Any, days: int = 90, limit: int | None = 100) -> dict[str, Any]:
    """Your own closed trades in the last `days`: where you make and lose money, and fills
    against your plan. Your bot / strategy trades are left out (the Bot page has those).
    `trades` lists the newest `limit` (None = all); the summary always counts every trade."""
    since = datetime.now(UTC) - timedelta(days=days)
    fills = await pool.fetch(
        "SELECT symbol, side, size, price, ts, origin, client_order_id, order_id, role"
        " FROM fills ORDER BY ts, fill_id"
    )
    prods = await _products(pool)
    cvs = {s: (p["cv"], p["inverse"]) for s, p in prods.items()}
    trips = [
        cp for cp in closed_positions([dict(f) for f in fills], cvs)
        if cp.closed_at >= since and is_own(cp.origin)
    ]  # fmt: skip
    series: dict[str, list[tuple[int, int]]] = {}
    trades = []
    for cp in trips:
        pr = prods.get(cp.symbol) or {"maker": D("0.0002"), "taker": D("0.0005")}
        fees = cp.maker_notional * pr["maker"] + cp.taker_notional * pr["taker"]
        t: dict[str, Any] = cp.as_dict() | {"pnl": cp.realized_pnl, "fees": round(fees, 4)}
        plan = await _plan(pool, cp.open_coid)
        side = cp.direction
        if plan and plan["planned"]:
            t["planned_entry"] = plan["planned"]
            t["slip_entry_bps"] = entry_slip_bps(side, plan["planned"], cp.entry_price)
        if plan and plan["stop"]:
            risk = abs((plan["planned"] or cp.entry_price) - plan["stop"])
            t["stop_loss"] = plan["stop"]
            if risk > 0:
                t["r"] = round((cp.exit_price - cp.entry_price) * side / risk, 2)
        if cp.exit_order_id is not None:
            ex = await pool.fetchrow(
                "SELECT stop_price, stop_order_type FROM orders WHERE id = $1", cp.exit_order_id
            )
            if ex and ex["stop_price"] is not None and ex["stop_order_type"] == "stop_loss_order":
                t["exit_stop"] = ex["stop_price"]
                t["slip_exit_bps"] = exit_slip_bps(side, D(ex["stop_price"]), cp.exit_price)
        if cp.symbol not in series:
            series[cp.symbol] = await _trend_series(pool, cp.symbol, since)
        tr = _trend_at(series[cp.symbol], cp.opened_at)
        t["trend"] = (
            None if tr is None else "flat" if tr == 0 else "with" if tr == side else "against"
        )
        t["opened_ist"] = as_ist(cp.opened_at)
        trades.append(t)
    card = report_card(trades)
    lim = await LimitStore(pool).load(None)
    card["days"] = days
    card["guard"] = {"bad_hours": lim.bad_hours, "mode": lim.bad_hours_mode}
    card["trades"] = sorted(trades, key=lambda t: t["closed_at"], reverse=True)[:limit]
    for t in card["trades"]:
        t.pop("net", None)
    return card


async def edges_card(pool: Any) -> dict[str, Any]:
    """Each bot / strategy: its last 20 trades against its own record (edge-fading guard)."""
    lim = await LimitStore(pool).load(None)
    flagged = {
        r["strategy"]: dict(r)
        for r in await pool.fetch("SELECT strategy, flagged_at, action FROM edge_checks")
    }
    rows = await edge_report(pool)
    for r in rows:
        r["flagged"] = flagged.get(r["strategy"])
        r["skipped"] = r["strategy"] in lim.edge_skip_set()
    return {"mode": lim.edge_guard, "recent": RECENT, "strategies": rows}
