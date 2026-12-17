"""Autopilot in the app: each symbol's book (paper), its open trade, its decisions, the
playbook it learned, its journal (why in / why out) and its readiness for live.

Changes: book on / off, risk per trade, trades per day, daily loss cap, resume after a pause.
All paper (no orders), so no step-up; every change is audited. Going live is not offered
here: it will be a separate, owner-approved step (step-up) through Risk -> Execution.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

import orjson
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.autopilot.profiles import PROFILES, SETUP_NAMES, Exits, units_of
from engine.autopilot.review import readiness, stats

router = APIRouter(tags=["autopilot"])


class BookBody(BaseModel):
    mode: Literal["off", "paper"] | None = None
    risk_usd: Decimal | None = Field(default=None, gt=0, le=Decimal(100))
    max_trades_day: int | None = Field(default=None, ge=0, le=50)
    daily_loss_r: Decimal | None = Field(default=None, gt=0, le=Decimal(20))
    resume: bool | None = None


def _trade(r: Any) -> dict[str, Any]:
    ctx_ = jload(r["context"]) or {}
    plan = jload(r["plan"]) or {}
    entry = float(r["entry"])
    stop0 = float(plan.get("stop") or r["stop_loss"])
    sl_units, unit = units_of(r["symbol"], entry - stop0)
    tp_units, _ = units_of(r["symbol"], float(r["take_profit"]) - entry)
    return {
        "unit": unit,
        "sl_units": sl_units,  # the original stop's distance, in the symbol's units
        "tp_units": tp_units,
        "id": r["id"],
        "symbol": r["symbol"],
        "side": r["side"],
        "size": r["size"],
        "entry": r["entry"],
        "stop": r["stop_loss"],
        "target": r["take_profit"],
        "risk_usd": r["risk_usd"],
        "opened_at": r["opened_at"],
        "closed_at": r["closed_at"],
        "exit_price": r["exit_price"],
        "exit_reason": r["exit_reason"],
        "exit_text": r["note"],
        "lesson": r.get("lesson"),
        "pnl_usd": r["pnl_usd"],
        "fees_usd": r["fees_usd"],
        "r": r["r_mult"],
        "mfe_r": r["mfe_r"],
        "mae_r": r["mae_r"],
        "setup": ctx_.get("setup"),
        "setup_name": ctx_.get("setup_name"),
        "why": ctx_.get("signal_why"),
        "context": ctx_,
        "plan": jload(r["plan"]) or {},
        "events": jload(r["events"]) or [],
    }


@router.get("/autopilot")
async def autopilot(
    limit: int = Query(50, ge=1, le=300),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    pool, redis, prefix = c.st.pool, c.st.bus.redis, c.st.bus.prefix
    books = []
    for b in await pool.fetch("SELECT * FROM autopilot_books ORDER BY symbol"):
        sym = b["symbol"]
        prof = PROFILES.get(sym)
        rs = [
            float(x["r_mult"])
            for x in await pool.fetch(
                "SELECT r_mult FROM bot_trades WHERE strategy = 'autopilot' AND symbol = $1"
                " AND mode = 'paper' AND r_mult IS NOT NULL ORDER BY closed_at",
                sym,
            )
        ]
        today = await pool.fetchrow(
            "SELECT count(*) AS n, coalesce(sum(r_mult), 0) AS r,"
            " coalesce(sum(pnl_usd), 0) AS pnl FROM bot_trades WHERE strategy = 'autopilot'"
            " AND symbol = $1 AND mode = 'paper' AND opened_at >= date_trunc('day', now())",
            sym,
        )
        open_ = await pool.fetchrow(
            "SELECT * FROM bot_trades WHERE strategy = 'autopilot' AND symbol = $1"
            " AND mode = 'paper' AND closed_at IS NULL",
            sym,
        )
        last = await redis.get(f"{prefix}autopilot:last:{sym}")
        log = await redis.lrange(f"{prefix}autopilot:log:{sym}", 0, 14)
        exits = Exits.from_dict(jload(b["exits"]), prof.exits if prof else Exits())
        last_px = await pool.fetchval(
            "SELECT close FROM candles WHERE symbol = $1 AND resolution = '1m'"
            " ORDER BY ts DESC LIMIT 1",
            sym,
        )
        px = float(last_px) if last_px else None
        band = None
        if prof and px:
            band = [
                prof.units(px * prof.min_stop_pct / 100),
                prof.units(px * prof.max_stop_pct / 100),
            ]
        books.append(
            {
                "symbol": sym,
                "label": prof.label if prof else sym,
                "mode": b["mode"],
                "risk_usd": b["risk_usd"],
                "max_trades_day": b["max_trades_day"],
                "daily_loss_r": b["daily_loss_r"],
                "paused_until": b["paused_until"],
                "pause_reason": b["pause_reason"],
                "stop_band_pct": [prof.min_stop_pct, prof.max_stop_pct] if prof else None,
                "unit": prof.unit if prof else "points",
                "price": px,
                # the stop band in the symbol's units at today's price
                "stop_band_units": band,
                "exits": exits.as_dict(),
                "exits_learned": b["exits"] is not None,
                "record": stats(rs),
                "ready": readiness(rs),
                "today": {"trades": today["n"], "r": today["r"], "pnl_usd": today["pnl"]},
                "open": _trade(open_) if open_ else None,
                "last": orjson.loads(last) if last else None,
                "log": [orjson.loads(x) for x in log],
            }
        )
    playbook = [
        {**dict(r), "setup_name": SETUP_NAMES.get(r["setup"], r["setup"])}
        for r in await pool.fetch("SELECT * FROM autopilot_playbook ORDER BY symbol, setup")
    ]
    journal = await pool.fetch(
        "SELECT * FROM bot_trades WHERE strategy = 'autopilot' AND closed_at IS NOT NULL"
        " ORDER BY closed_at DESC LIMIT $1",
        limit,
    )
    return {
        "books": books,
        "playbook": playbook,
        "journal": [_trade(r) for r in journal],
        "setup_names": SETUP_NAMES,
    }


@router.put("/autopilot/{symbol}")
async def set_book(symbol: str, body: BookBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    cur = await c.st.pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = $1", symbol)
    if cur is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"no autopilot book {symbol}"})
    changes: dict[str, Any] = {}
    for k in ("mode", "risk_usd", "max_trades_day", "daily_loss_r"):
        v = getattr(body, k)
        if v is not None and v != cur[k]:
            changes[k] = v
    sets, vals = [], []
    for k, v in changes.items():
        vals.append(v)
        sets.append(f"{k} = ${len(vals)}")
    if body.resume and cur["paused_until"] is not None:
        sets.append("paused_until = NULL, pause_reason = NULL")
        changes["resume"] = True
    if not changes:
        return {"changed": {}}
    vals += [c.actor, symbol]
    await c.st.pool.execute(
        f"UPDATE autopilot_books SET {', '.join(sets)}, updated_by = ${len(vals) - 1},"  # noqa: S608
        f" updated_at = now() WHERE symbol = ${len(vals)}",
        *vals,
    )
    out = {k: str(v) if isinstance(v, Decimal) else v for k, v in changes.items()}
    await c.audit("autopilot.book", symbol, changes=out)
    return {"changed": out}
