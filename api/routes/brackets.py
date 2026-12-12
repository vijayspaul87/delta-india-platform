"""Per-symbol stop-loss / take-profit distances in price points (Risk page table).

A row overrides the stop % and R:R for its symbol in the order ticket, Mattermost setups and
TradingView auto-brackets. Suggestions come from the stored candles (1.5 x ATR of 15m). Every
change needs a fresh step-up and is audited.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from engine.common.trading.brackets import suggest_preset
from engine.common.trading.limits import LimitStore

router = APIRouter(tags=["risk"])


class PresetBody(BaseModel):
    stop_points: Decimal = Field(gt=0, le=Decimal(1_000_000))
    target_points: Decimal = Field(gt=0, le=Decimal(1_000_000))


async def _tick(c: Ctx, symbol: str) -> Decimal | None:
    v = await c.st.pool.fetchval("SELECT tick_size FROM products WHERE symbol = $1", symbol)
    return Decimal(v) if v is not None else None


@router.get("/bracket-presets")
async def presets(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    rows = await c.st.pool.fetch("SELECT * FROM bracket_presets ORDER BY symbol")
    out = [
        {
            **dict(r),
            "reward_risk": (r["target_points"] / r["stop_points"]).quantize(Decimal("0.01")),
        }
        for r in rows
    ]
    symbols = list(dict.fromkeys([*c.st.settings.md_symbol_list, *(r["symbol"] for r in rows)]))
    suggestions, instruments = [], []
    for sym in symbols:
        lim = await LimitStore(c.st.pool).load(sym)
        sug = await suggest_preset(c.st.pool, sym, lim.reward_risk, await _tick(c, sym))
        if sug:
            suggestions.append(sug | {"reward_risk": lim.reward_risk})
        inst = await instrument(c, sym, lim.default_order_size)
        if inst:
            instruments.append(inst)
    for p in out:  # what the preset means in USD at the default order size
        inst = next((i for i in instruments if i["symbol"] == p["symbol"]), None)
        if inst and inst["usd_per_point_per_lot"] is not None:
            lots = inst["default_order_size"]
            p["usd_at_sl"] = p["stop_points"] * inst["usd_per_point_per_lot"] * lots
            p["usd_at_tp"] = p["target_points"] * inst["usd_per_point_per_lot"] * lots
            p["default_order_size"] = lots
    return {"presets": out, "suggestions": suggestions, "instruments": instruments}


async def instrument(c: Ctx, symbol: str, default_size: int) -> dict[str, Any] | None:
    """Point value per lot from Delta's product data. Linear (vanilla) contracts:
    PnL = lots x contract_value x points; inverse ones are not priced in points here."""
    r = await c.st.pool.fetchrow(
        "SELECT contract_value, tick_size, raw FROM products WHERE symbol = $1", symbol
    )
    if r is None or not r["contract_value"]:
        return None
    raw = jload(r["raw"]) or {}
    cv = Decimal(r["contract_value"])
    inverse = raw.get("notional_type") == "inverse"
    per_lot = None if inverse else cv
    return {
        "symbol": symbol,
        "contract_value": cv,
        "unit": raw.get("contract_unit_currency") or "",
        "tick_size": r["tick_size"],
        "inverse": inverse,
        "usd_per_point_per_lot": per_lot,
        "lots_for_usd_per_point": (1 / per_lot).quantize(Decimal(1)) if per_lot else None,
        "default_order_size": default_size,
        "usd_per_point_at_default": per_lot * default_size if per_lot else None,
        "maker": raw.get("maker_commission_rate"),
        "taker": raw.get("taker_commission_rate"),
    }


@router.put("/bracket-presets/{symbol}")
async def set_preset(symbol: str, body: PresetBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    if not await c.st.pool.fetchval("SELECT 1 FROM products WHERE symbol = $1", symbol):
        raise HTTPException(422, {"error": "unknown_symbol", "detail": symbol})
    c.require_stepup("changing a stop-loss / take-profit preset")
    await c.st.pool.execute(
        "INSERT INTO bracket_presets (symbol, stop_points, target_points, updated_by)"
        " VALUES ($1,$2,$3,$4) ON CONFLICT (symbol) DO UPDATE SET"
        " stop_points = EXCLUDED.stop_points, target_points = EXCLUDED.target_points,"
        " updated_by = EXCLUDED.updated_by, updated_at = now()",
        symbol,
        body.stop_points,
        body.target_points,
        c.actor,
    )
    await c.audit(
        "risk.bracket_preset",
        symbol,
        stop_points=str(body.stop_points),
        target_points=str(body.target_points),
    )
    return {"symbol": symbol, **body.model_dump()}


@router.delete("/bracket-presets/{symbol}")
async def delete_preset(symbol: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("removing a stop-loss / take-profit preset")
    n = await c.st.pool.execute("DELETE FROM bracket_presets WHERE symbol = $1", symbol)
    if n.endswith(" 0"):
        raise HTTPException(404, {"error": "not_found", "detail": symbol})
    await c.audit("risk.bracket_preset_deleted", symbol)
    return {"symbol": symbol, "deleted": True}
