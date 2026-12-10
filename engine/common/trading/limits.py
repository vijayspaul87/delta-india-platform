"""Risk limits: code defaults, overridden by rows in risk_limits (global '*' or per symbol).

Every change is written to the audit log. Defaults are deliberately small for testnet.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg
import orjson
from pydantic import BaseModel, ConfigDict, Field

from engine.common.trading.audit import audit

GLOBAL = "*"


class RiskLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_order_size: int = Field(default=500, gt=0)  # contracts per order
    max_order_notional: Decimal = Decimal(5_000)  # quote ccy (USD)
    max_position_notional: Decimal = Decimal(10_000)  # per symbol, incl. open orders
    max_total_exposure: Decimal = Decimal(25_000)  # all symbols
    max_leverage: Decimal = Decimal(10)
    max_daily_loss: Decimal = Decimal(500)  # in pnl_asset, vs. equity at UTC day start
    pnl_asset: str = "USD"
    max_open_orders: int = 50
    min_liq_distance_pct: Decimal = Decimal(5)  # liq price must be >= this % from mark
    price_band_pct: Decimal = Decimal(5)  # limit/stop price must be within this % of mark
    max_mark_age_s: int = 30
    max_orders_per_minute: int = 30
    # name -> {"symbols": [...], "max_notional": n}: correlated products share a budget
    correlation_groups: dict[str, dict[str, Any]] = Field(
        default_factory=lambda: {
            "crypto_majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 20_000}
        }
    )


FIELDS = set(RiskLimits.model_fields)


class LimitStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def load(self, symbol: str | None = None) -> RiskLimits:
        rows = await self.pool.fetch(
            "SELECT scope, name, value FROM risk_limits WHERE scope = $1 OR scope = $2",
            GLOBAL,
            symbol or GLOBAL,
        )
        merged: dict[str, Any] = {}
        # global first, then symbol overrides
        for r in sorted(rows, key=lambda r: r["scope"] != GLOBAL):
            if r["name"] in FIELDS:
                v = r["value"]
                merged[r["name"]] = orjson.loads(v) if isinstance(v, str) else v
        return RiskLimits.model_validate(merged)

    async def set(self, name: str, value: Any, *, actor: str, scope: str = GLOBAL) -> None:
        if name not in FIELDS:
            raise ValueError(f"unknown risk limit {name!r}")
        RiskLimits.model_validate({name: value})  # validate type
        encoded = orjson.dumps(value, default=str).decode()
        async with self.pool.acquire() as conn, conn.transaction():
            before = await conn.fetchval(
                "SELECT value FROM risk_limits WHERE scope = $1 AND name = $2", scope, name
            )
            await conn.execute(
                "INSERT INTO risk_limits (scope, name, value, updated_by)"
                " VALUES ($1, $2, $3::jsonb, $4)"
                " ON CONFLICT (scope, name) DO UPDATE SET value = EXCLUDED.value,"
                " updated_by = EXCLUDED.updated_by, updated_at = now()",
                scope,
                name,
                encoded,
                actor,
            )
            await audit(
                conn,
                actor,
                "risk_limit.set",
                f"{scope}:{name}",
                before=None if before is None else orjson.loads(before),
                after=value,
            )
