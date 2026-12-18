"""Size tiers (500 to 5,000 contracts in steps of 500): one set of core risk limits per tier.

Applying a tier writes its values into the global risk limits (risk_limits scope '*'), so Risk
enforces them exactly as limits set by hand; per-symbol overrides still win. Unedited tiers are
derived from the size at the current BTCUSD price (one contract = contract value x price):
order notional 1.05x the size's notional (room for price moves), position 1.25x, total
exposure and correlated-group cap 1.5x, daily loss 1 % of one full order; 100x leverage with a
0.25 % liquidation-distance minimum (the owner's "100x, 500-contract lots" preset); the other
limits as on the live server. Edited tiers are stored in risk_profiles.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common import jsonx
from engine.common.trading.limits import RiskLimits

TIERS = list(range(500, 5001, 500))
REF_SYMBOL = "BTCUSD"
FALLBACK_USD_PER_CONTRACT = Decimal(50)  # 0.001 BTC at $50,000, until a price is known
FIELDS = [
    "max_order_size",
    "max_order_notional",
    "max_position_notional",
    "max_total_exposure",
    "max_leverage",
    "max_daily_loss",
    "pnl_asset",
    "max_open_orders",
    "min_liq_distance_pct",
    "price_band_pct",
    "max_mark_age_s",
    "max_orders_per_minute",
]
FIXED: dict[str, Any] = {
    "max_leverage": 100,
    "pnl_asset": "USD",
    "max_open_orders": 10,
    "min_liq_distance_pct": 0.25,
    "price_band_pct": 2,
    "max_mark_age_s": 10,
    "max_orders_per_minute": 10,
}


def _up(v: Decimal, step: int) -> int:
    return int(math.ceil(v / step) * step)


def default_tier(contracts: int, usd_per_contract: Decimal) -> dict[str, Any]:
    notional = Decimal(contracts) * usd_per_contract
    return {
        "max_order_size": contracts,
        "max_order_notional": _up(notional * Decimal("1.05"), 1000),
        "max_position_notional": _up(notional * Decimal("1.25"), 1000),
        "max_total_exposure": _up(notional * Decimal("1.5"), 1000),
        "max_daily_loss": _up(notional / 100, 10),
        **FIXED,
    }


async def usd_per_contract(pool: asyncpg.Pool) -> Decimal:
    """Dollars per BTCUSD contract now (contract value x latest mark)."""
    r = await pool.fetchrow(
        "SELECT p.contract_value, m.price FROM products p, LATERAL (SELECT price FROM"
        " mark_prices WHERE symbol = p.symbol ORDER BY ts DESC LIMIT 1) m WHERE p.symbol = $1",
        REF_SYMBOL,
    )
    if r is None or not r["contract_value"] or not r["price"]:
        return FALLBACK_USD_PER_CONTRACT
    return Decimal(r["contract_value"]) * Decimal(r["price"])


def check(contracts: int, limits: dict[str, Any], usd: Decimal) -> dict[str, Any]:
    """A tier's limits: every field, valid as risk limits. Raises ValueError otherwise."""
    if contracts not in TIERS:
        raise ValueError("tiers are 500 to 5000 contracts in steps of 500")
    unknown = set(limits) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown limits: {', '.join(sorted(unknown))}")
    merged = {**default_tier(contracts, usd), **limits}
    RiskLimits.model_validate(merged)  # same types and bounds as the Risk page
    return merged


async def load_tiers(pool: asyncpg.Pool) -> tuple[list[dict[str, Any]], int | None, Decimal]:
    usd = await usd_per_contract(pool)
    rows = {
        r["contracts"]: r
        for r in await pool.fetch(
            "SELECT contracts, limits, updated_by, updated_at FROM risk_profiles"
        )
    }
    active = await pool.fetchval("SELECT contracts FROM risk_profile_active WHERE id = 1")
    tiers = []
    for n in TIERS:
        r = rows.get(n)
        stored: dict[str, Any] = {}
        if r:
            stored = jsonx.loads(r["limits"]) if isinstance(r["limits"], str) else r["limits"]
        tiers.append(
            {
                "contracts": n,
                "limits": {**default_tier(n, usd), **stored},
                "edited": bool(r),
                "updated_by": r["updated_by"] if r else None,
                "updated_at": r["updated_at"] if r else None,
            }
        )
    return tiers, active, usd
