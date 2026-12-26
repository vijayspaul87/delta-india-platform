"""Risk limits: code defaults, overridden by rows in risk_limits (global '*' or per symbol).

Every change is written to the audit log. Defaults are deliberately small for testnet.
"""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any, Literal

import asyncpg
from pydantic import BaseModel, ConfigDict, Field, field_validator

from engine.common import jsonx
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
    # Equity-based limits (0 = off: the fixed dollar limits above apply). When set they replace
    # them, from the live equity: order notional M x equity, position 1.2 M, total exposure and
    # every correlated group 1.5 M; daily loss D % of the equity at the UTC day start.
    equity_notional_multiple: Decimal = Field(default=Decimal(0), ge=0, le=200)
    daily_loss_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    # every order that adds risk needs a bracket stop-loss on the protective side (strategy
    # runner entries are exempt: the runner places its exchange stop on the fill and closes
    # the position if that stop is refused)
    require_stop_loss: bool = False
    # Stop-loss / take-profit defaults: the stop sits default_stop_pct % from the entry and
    # the take-profit reward_risk times that distance on the other side (1:2 -> 2). Used by
    # the order ticket and, when auto_bracket_alerts is on, added to TradingView entries
    # that arrive without their own stop-loss / take-profit.
    reward_risk: Decimal = Field(default=Decimal(2), gt=0, le=50)
    default_stop_pct: Decimal = Field(default=Decimal("0.5"), gt=0, le=50)
    auto_bracket_alerts: bool = True
    # Default order size (contracts), per symbol. LIVE orders only (real money): the size the
    # Mattermost "Place order" button sends (setup cards / /entry, after the TOTP code) and the
    # app's order ticket starts at (changeable per order), with SL / TP from default_stop_pct
    # and reward_risk. 0 (the default) = Mattermost orders are off, on purpose: set a small size
    # on the Risk page to place real orders from Mattermost. Paper trading and the bot / the
    # strategies never use it (they size their own trades; paper: PAPER_CONTRACTS). Applying an
    # order size tier sets the maximum (max_order_size), not this.
    default_order_size: int = Field(default=0, ge=0)
    # Position guard: any open position (also ones opened by hand on Delta) without a
    # stop-loss / take-profit gets them added (engine/common/trading/guard.py).
    auto_protect_positions: bool = True
    # On: a position opened outside this app (by hand on Delta's site / app) is left alone:
    # no stop-loss / take-profit added, no trailing or part profit from the Risk page
    # switches. A box you tick on that position still counts; the kill switch still closes it.
    leave_external_positions: bool = False
    # Trailing stop, one global switch (engine/common/trading/trail.py): manual and bot
    # positions (live and paper) trail their stop trail_atr x the ATR of trail_minutes candles
    # behind the best price once trail_after_r R in profit; strategies trail (with their own
    # settings) only while it is on. Switching it off needs step-up.
    trailing_stop: bool = True
    trail_atr: Decimal = Field(default=Decimal(10), gt=0, le=50)
    trail_after_r: Decimal = Field(default=Decimal(1), ge=0, le=10)
    trail_minutes: int = Field(default=30, ge=1, le=240)
    # Your own live orders trail only when you tick "Trail stop" (or switch it on for an open
    # position): at +order_trail_be_r R the stop goes to break-even (entry + fees; 0 = skip that
    # step), from +order_trail_after_r R it follows order_trail_atr x the ATR of
    # order_trail_minutes candles behind the best price (never closer than half the first risk).
    order_trail_be_r: Decimal = Field(default=Decimal(1), ge=0, le=10)
    order_trail_after_r: Decimal = Field(default=Decimal("1.5"), ge=0, le=20)
    order_trail_atr: Decimal = Field(default=Decimal(2), gt=0, le=20)
    order_trail_minutes: int = Field(default=15, ge=1, le=240)
    # Global switches for your own positions (the order's / position's box overrides them):
    # trail every one of them, and take part of the profit early on every one of them. When on,
    # the boxes start ticked; untick one to leave that order out.
    my_trail_all: bool = False
    my_partial_all: bool = False
    # Part profit: at +order_partial_r R (price vs entry, measured on the mark) close
    # order_partial_pct % of the position; the stop and the target keep the rest.
    order_partial_r: Decimal = Field(default=Decimal(1), gt=0, le=10)
    order_partial_pct: Decimal = Field(default=Decimal(50), ge=10, le=90)
    # Your losing hours (IST hours, "22,23,0"): off, warn (the ticket asks you to confirm each
    # order) or block (Risk refuses your orders that add risk in those hours).
    bad_hours: str = Field(default="", max_length=100)
    bad_hours_mode: Literal["off", "warn", "block"] = "off"
    # Edge-fading guard (bots and strategies): when a strategy's recent trades do clearly worse
    # than its own record, alert, or pause it too. edge_guard_skip: strategies it leaves alone.
    edge_guard: Literal["off", "alert", "pause"] = "alert"
    edge_guard_skip: str = Field(default="", max_length=500)
    # Stop and target sanity for every new order that adds risk (yours and the bots'):
    # min_stop_pct: a bracket stop closer than this % of the price is refused (spread and noise
    # take it out; 0 = off); min_rr: with both a stop and a target, the reward : risk measured
    # from the price now (the mark for a market order) must be at least this (0 = off: the
    # ticket still shows it), so a move that already happened is not chased;
    # daily_loss_at_stops: today's loss plus what every open position would lose at its stop
    # plus this order's loss at its stop must stay under the daily loss limit.
    min_stop_pct: Decimal = Field(default=Decimal("0.05"), ge=0, le=10)
    min_rr: Decimal = Field(default=Decimal(0), ge=0, le=20)
    daily_loss_at_stops: bool = False
    # The most one position may lose at its stop, as a % of the equity: the position as it
    # would be after the order, what was already open and resting included (adding to a trade
    # counts). warn: an alert when an open position is past it, also one opened by hand on
    # Delta; block: Risk also refuses the order that would take it past the cap.
    max_position_risk_pct: Decimal = Field(default=Decimal(1), gt=0, le=100)
    position_risk_mode: Literal["off", "warn", "block"] = "warn"
    # Automated entries (bot and strategies, paper and live; engine/common/trading/
    # entryguard.py): none from news_blackout_min before to after a high-impact release, and a
    # strategy pauses until tomorrow (UTC) after breaker_losses losses in a row or
    # breaker_daily_r R lost today. 0 = off (switching off or raising needs step-up).
    news_blackout_min: int = Field(default=30, ge=0, le=240)
    breaker_losses: int = Field(default=4, ge=0, le=50)
    breaker_daily_r: Decimal = Field(default=Decimal(3), ge=0, le=50)
    # name -> {"symbols": [...], "max_notional": n}: correlated products share a budget
    correlation_groups: dict[str, dict[str, Any]] = Field(
        default_factory=lambda: {
            "crypto_majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 20_000}
        }
    )

    @field_validator("bad_hours")
    @classmethod
    def _hours(cls, v: str) -> str:
        return ",".join(str(h) for h in sorted(parse_hours(v)))

    def bad_hour_set(self) -> set[int]:
        return parse_hours(self.bad_hours)

    def edge_skip_set(self) -> set[str]:
        return {x.strip() for x in self.edge_guard_skip.split(",") if x.strip()}


def parse_hours(v: str) -> set[int]:
    """'22, 23,0' -> {22, 23, 0}; ranges like '22-1' wrap past midnight. Hours 0-23 (IST)."""
    out: set[int] = set()
    for part in (v or "").replace(" ", "").split(","):
        if not part:
            continue
        a, _, b = part.partition("-")
        if not a.isdigit() or (b and not b.isdigit()):
            raise ValueError(f"not an hour: {part!r}")
        lo, hi = int(a), int(b or a)
        if lo > 23 or hi > 23:
            raise ValueError(f"hours are 0-23: {part!r}")
        h = lo
        while True:
            out.add(h)
            if h == hi:
                break
            h = (h + 1) % 24
    return out


FIELDS = set(RiskLimits.model_fields)

# Code defaults on the LIVE exchange (DELTA_ENV=production): small and strict, for trading at
# minimum size first (docs/GO_LIVE_PLAN.md). The owner raises them on the Risk page (step-up),
# which stores rows that override these. Testnet keeps the defaults in RiskLimits.
LIVE_DEFAULTS: dict[str, Any] = {
    "max_order_size": 50,
    "max_order_notional": Decimal(2_500),
    "max_position_notional": Decimal(2_500),
    "max_total_exposure": Decimal(5_000),
    "max_leverage": Decimal(10),
    "max_daily_loss": Decimal(50),
    "max_open_orders": 10,
    "price_band_pct": Decimal(2),
    "max_mark_age_s": 10,
    "max_orders_per_minute": 10,
    "require_stop_loss": True,
    "reward_risk": Decimal(2),
    "default_stop_pct": Decimal("0.25"),  # inside the ~0.5% liquidation distance at 100x
    "auto_bracket_alerts": True,
    "correlation_groups": {
        "crypto_majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 5_000}
    },
}


def live_environment() -> bool:
    """True when this process trades the live exchange (DELTA_ENV=production)."""
    env = os.environ.get("DELTA_ENV")
    if env is not None:
        return env.strip().lower() == "production"
    # not exported: read it where the Execution agent does (.env), so no process can see
    # "testnet" while orders go to the live exchange
    from engine.common.config import DeltaEnv, get_settings

    return get_settings().delta_env is DeltaEnv.PRODUCTION


class LimitStore:
    def __init__(self, pool: asyncpg.Pool, *, live: bool | None = None) -> None:
        self.pool = pool
        self.live = live_environment() if live is None else live

    def defaults(self) -> dict[str, Any]:
        return dict(LIVE_DEFAULTS) if self.live else {}

    async def load(self, symbol: str | None = None) -> RiskLimits:
        rows = await self.pool.fetch(
            "SELECT scope, name, value FROM risk_limits WHERE scope = $1 OR scope = $2",
            GLOBAL,
            symbol or GLOBAL,
        )
        merged: dict[str, Any] = self.defaults()
        # global first, then symbol overrides
        for r in sorted(rows, key=lambda r: r["scope"] != GLOBAL):
            if r["name"] in FIELDS:
                v = r["value"]
                merged[r["name"]] = jsonx.loads(v) if isinstance(v, str) else v
        return RiskLimits.model_validate(merged)

    async def set(self, name: str, value: Any, *, actor: str, scope: str = GLOBAL) -> None:
        if name not in FIELDS:
            raise ValueError(f"unknown risk limit {name!r}")
        RiskLimits.model_validate({name: value})  # validate type
        encoded = jsonx.dumps(value, default=str).decode()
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
                before=None if before is None else jsonx.loads(before),
                after=value,
            )
