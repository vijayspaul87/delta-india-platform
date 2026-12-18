"""Product facts the autopilot needs (contract value, tick, fees), read from products."""

from __future__ import annotations

from typing import Any

from engine.common import jsonx


async def product_info(pool: Any, symbol: str) -> dict[str, float]:
    r = await pool.fetchrow(
        "SELECT contract_value, tick_size, raw FROM products WHERE symbol = $1", symbol
    )
    raw: dict[str, Any] = {}
    if r and r["raw"]:
        raw = jsonx.loads(r["raw"]) if isinstance(r["raw"], str | bytes) else dict(r["raw"])
    return {
        "cv": float(r["contract_value"]) if r and r["contract_value"] else 0.001,
        "tick": float(r["tick_size"]) if r and r["tick_size"] else 0.0,
        "maker": float(raw.get("maker_commission_rate") or 0.0002),
        "taker": float(raw.get("taker_commission_rate") or 0.0005),
    }
