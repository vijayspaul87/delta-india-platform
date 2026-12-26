"""Facts of a product (contract value, tick, fees), the size for a risk, and gold's closed hours."""

from __future__ import annotations

from datetime import UTC, datetime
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


def size_for(risk_usd: float, risk_pts: float, contract_value: float, cap: int = 100_000) -> int:
    """Contracts so that the stop loses about risk_usd (rounded down); 0 = cannot."""
    per = risk_pts * contract_value
    if per <= 0:
        return 0
    return max(0, min(int(risk_usd / per), cap))


def gold_closed(ts: datetime) -> str | None:
    """Why no new gold trade now (the gold market behind XAUT is shut), else None."""
    t = ts.astimezone(UTC)
    wd, h = t.weekday(), t.hour  # Monday 0
    if wd == 5 or (wd == 4 and h >= 21) or (wd == 6 and h < 22):
        return "gold market closed for the weekend"
    if h == 21 and wd < 5:
        return "gold market daily break (21:00-22:00 UTC)"
    return None
