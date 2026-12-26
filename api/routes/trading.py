"""Order actions, kill switch, risk limits, leverage, strategy state.

Every order action becomes an order intent (origin=manual) that goes Risk -> Execution; the
API never calls Delta's order endpoints and holds no API keys.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from api.deps import Ctx, ctx, jload, rate_limit_orders
from api.routes.market import current_leverage, dec, get_product
from engine.analysis import longcheck
from engine.common import jsonx
from engine.common.trading import profiles
from engine.common.trading.intents import IntentRecord, IntentStore
from engine.common.trading.killswitch import get_kill_state, set_kill_state
from engine.common.trading.limits import (
    FIELDS,
    LimitStore,
    RiskLimits,
    live_environment,
    parse_hours,
)
from engine.common.trading.models import Action, OrderIntent, OrderKind, PlaceParams, Status
from engine.common.trading.orders import notional_usd, split_refusal
from engine.common.trading.report import IST
from engine.common.trading.risk import evaluate
from engine.common.trading.state import latest_mark, load_risk_context
from engine.common.trading.streams import ALERTS, CONTROL, submit_intent
from engine.strategies.registry import SCHEMAS as STRATEGY_SCHEMAS
from engine.strategies.registry import InvalidParams
from engine.strategies.registry import schema as strategy_schema
from engine.strategies.registry import validate as validate_params

router = APIRouter(tags=["trading"])

# Strategies the strategy runner agent trades (those with a settings schema).
STRATEGY_RUNNERS: frozenset[str] = frozenset(STRATEGY_SCHEMAS)

STRATEGY_STATES = ("research", "backtested", "paper", "live_small", "live")


class PlaceOrderBody(PlaceParams):
    symbol: str = Field(min_length=1, max_length=40)
    # The position this order opens / adds to: "Trail stop" (its stop-loss follows the price)
    # and "Part profit" (close part of it early); engine/common/trading/trail.py. Not sent to
    # Delta. None = follow the Risk page switches (my_trail_all / my_partial_all).
    trail: bool | None = None
    partial: bool | None = None


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trail: bool | None = None
    partial: bool | None = None


class ModifyBody(BaseModel):
    symbol: str
    size: int | None = Field(default=None, gt=0)
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)


class CloseBody(BaseModel):
    percent: Decimal = Field(default=Decimal(100), gt=0, le=100)


class LeverageBody(BaseModel):
    symbol: str
    leverage: Decimal = Field(gt=0)


class KillBody(BaseModel):
    active: bool = True
    reason: str = Field(default="kill switch from API", max_length=500)


class StrategyStateBody(BaseModel):
    state: Literal["research", "backtested", "paper", "live_small", "live"] | None = None
    paused: bool | None = None


async def _submit(
    c: Ctx, resp: Response, action: Action, symbol: str | None, wait_s: float, **params: Any
) -> dict[str, Any]:
    await rate_limit_orders(c)
    key = f"api:{c.session.user.id}:{c.idempotency_key}"
    try:
        intent = OrderIntent.create("manual", action, symbol, idempotency_key=key, **params)
    except ValueError as e:
        raise HTTPException(422, {"error": "invalid_order", "detail": str(e)}) from None
    rec, created = await submit_intent(c.st.pool, c.st.bus, intent, actor=c.actor)
    if created:
        await c.audit(f"api.{action.value}", str(intent.id), symbol=symbol, params=intent.params)
        resp.status_code = 201
    else:
        resp.headers["Idempotent-Replay"] = "true"
    final = await _wait(IntentStore(c.st.pool), rec, wait_s)
    return final.summary() | {"replayed": not created}


async def _wait(store: IntentStore, rec: IntentRecord, wait_s: float) -> IntentRecord:
    deadline = time.monotonic() + wait_s
    cur = rec
    while not cur.status.final and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
        cur = await store.get(rec.intent.id) or cur
    return cur


async def _order_price(c: Ctx, symbol: str, price: Decimal | None) -> Decimal | None:
    if price is not None:
        return price
    from datetime import UTC, datetime

    mark = await latest_mark(c.st.pool, symbol, datetime.now(UTC))
    return None if mark is None else mark.price


async def _order_notional(c: Ctx, symbol: str, size: int, price: Decimal | None) -> Decimal:
    product = await get_product(c, symbol)
    px = await _order_price(c, symbol, price)
    if px is None:
        return Decimal(0)  # Risk will reject: no mark price
    return notional_usd(product, size, px)


def _stepup_needed(c: Ctx, notional: Decimal, reduce_only: bool) -> bool:
    return notional > Decimal(str(c.st.settings.api_stepup_order_notional)) and not reduce_only


# ------------------------------------------------------------------ orders


@router.post("/orders")
async def place_order(
    body: PlaceOrderBody,
    resp: Response,
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    if (body.trail or body.partial) and (body.reduce_only or not body.bracket_stop_loss_price):
        raise HTTPException(
            422,
            {"error": "plan_needs_stop",
             "detail": "Trail stop and part profit need a stop-loss on an order that opens"
             " or adds."},
        )  # fmt: skip
    notional = await _order_notional(c, body.symbol, body.size, body.limit_price or body.stop_price)
    if _stepup_needed(c, notional, body.reduce_only):
        c.require_stepup(f"an order of {notional:.0f} USD notional")
    params = body.model_dump(mode="json", exclude=PLAN_KEYS, exclude_none=True)
    out = await _submit(c, resp, Action.PLACE, body.symbol, wait_s, **params)
    chosen = (body.trail, body.partial) != (None, None) and not body.reduce_only
    if chosen and out.get("status") not in (Status.REJECTED.value, Status.FAILED.value):
        side = 1 if body.side.value == "buy" else -1
        await _set_plan(c, body.symbol.upper(), side, body.trail, body.partial, seen_open=False)
        out["plan"] = {"trail": body.trail, "partial": body.partial}
    return out


PLAN_KEYS = {"symbol", "trail", "partial"}


async def _set_plan(
    c: Ctx, symbol: str, side: int, trail: bool | None, partial: bool | None, *, seen_open: bool
) -> None:
    """Remember your choice for this symbol's position (on this side). A choice left out (None)
    keeps what that position had (adding to a trailing position keeps it trailing)."""
    await c.st.pool.execute(
        "INSERT INTO position_plans (symbol, side, trail, partial, set_by, seen_open)"
        " VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (symbol) DO UPDATE SET"
        " trail = CASE WHEN $3::boolean IS NOT NULL THEN $3"
        "  WHEN position_plans.side = $2 THEN position_plans.trail END,"
        " partial = CASE WHEN $4::boolean IS NOT NULL THEN $4"
        "  WHEN position_plans.side = $2 THEN position_plans.partial END,"
        " partial_done = position_plans.partial_done AND position_plans.side = $2,"
        " seen_open = $6 OR (position_plans.seen_open AND position_plans.side = $2),"
        " side = $2, set_by = $5, set_at = now()",
        symbol, side, trail, partial, c.actor, seen_open,
    )  # fmt: skip
    await c.audit("plan.set", symbol, side=side, trail=trail, partial=partial)


def _rr_now(body: Any, price: Decimal | None) -> Decimal | None:
    """Reward : risk of the order's target vs its stop, from the price it would fill at now."""
    sl, tp = body.bracket_stop_loss_price, body.bracket_take_profit_price
    if price is None or sl is None or tp is None or body.reduce_only:
        return None
    risk, reward = price - sl, tp - price
    if body.side.value == "sell":
        risk, reward = -risk, -reward
    return (reward / risk).quantize(Decimal("0.01")) if risk > 0 else Decimal(0)


class PreviewBody(PlaceOrderBody):
    leverage: Decimal | None = Field(default=None, gt=0)


def approx_liquidation(
    entry: Decimal, leverage: Decimal, mm_pct: Decimal, long: bool, inverse: bool
) -> Decimal | None:
    """Isolated-margin estimate. Delta has no pre-trade liquidation estimator, so this is
    approximate (ignores fees, funding and the bankruptcy-price buffer)."""
    if leverage <= 0 or entry <= 0:
        return None
    im, mm = 1 / leverage, mm_pct / 100
    if inverse:
        denom = (1 + im - mm) if long else (1 - im + mm)
        return entry / denom if denom > 0 else None
    liq = entry * (1 - im + mm) if long else entry * (1 + im - mm)
    return liq if liq > 0 else None


@router.post("/orders/preview")
async def preview_order(body: PreviewBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """What an order would cost and whether Risk would pass it right now. Changes nothing:
    no intent is created, nothing is sent, nothing is audited."""
    product = await get_product(c, body.symbol)
    extra = product.model_extra or {}
    inverse = extra.get("notional_type") == "inverse"
    price = await _order_price(c, body.symbol, body.limit_price or body.stop_price)
    notional = notional_usd(product, body.size, price) if price is not None else None
    lev_now, lev_source = await current_leverage(c, product)
    lev = body.leverage or lev_now
    if body.leverage is not None:
        lev_source = "requested"
    mm_pct = dec(extra.get("maintenance_margin"))
    im_pct = dec(extra.get("initial_margin"))
    taker = body.kind is not OrderKind.LIMIT or body.time_in_force.value == "ioc"
    maker_rate = dec(extra.get("maker_commission_rate"))
    taker_rate = dec(extra.get("taker_commission_rate"))
    fee_rate = maker_rate if body.post_only else taker_rate
    params = body.model_dump(
        mode="json", exclude={"symbol", "leverage", "trail"}, exclude_none=True
    )
    try:
        intent = OrderIntent.create(
            "manual", Action.PLACE, body.symbol, idempotency_key="preview", **params
        )
    except ValueError as e:
        raise HTTPException(422, {"error": "invalid_order", "detail": str(e)}) from None
    risk_ctx = await load_risk_context(c.st.pool, c.st.products, body.symbol)
    decision = evaluate(intent, risk_ctx)
    stepup = notional is not None and _stepup_needed(c, notional, body.reduce_only)
    return {
        "symbol": body.symbol,
        "price": price,
        "price_source": "order" if (body.limit_price or body.stop_price) else "mark",
        "notional": notional,
        "leverage": lev,
        "leverage_source": lev_source,
        "max_leverage": (Decimal(100) / im_pct).quantize(Decimal("0.01")) if im_pct else None,
        "margin": (notional / lev) if notional is not None and lev else None,
        "fee_rate": fee_rate,
        "fee_role": "maker" if body.post_only else ("taker" if taker else "taker (if it crosses)"),
        "fee": (notional * fee_rate) if notional is not None and fee_rate is not None else None,
        "liquidation_price_approx": (
            approx_liquidation(price, lev, mm_pct, body.side.value == "buy", inverse)
            if price is not None and lev and mm_pct is not None and not body.reduce_only
            else None
        ),
        "maintenance_margin_pct": mm_pct,
        "step_up_required": stepup,
        "stepped_up": c.session.stepped_up(c.st.settings.api_stepup_min),
        "stepup_threshold": c.st.settings.api_stepup_order_notional,
        "risk": {
            "approved": decision.approved,
            "reason": decision.reason,
            "checks": decision.checks_json(),
        },
        "bad_hour": _bad_hour(risk_ctx.limits_for(body.symbol), body.reduce_only),
        "rr_now": _rr_now(body, price),
        "note": "estimates: fees exclude taxes; liquidation price is approximate (isolated "
        "margin, no fees or funding)",
    }


def _bad_hour(lim: RiskLimits, reduce_only: bool) -> dict[str, Any] | None:
    """Now is one of your losing hours (Risk page): warn = the ticket asks you to confirm;
    block = Risk refuses (the preview's risk check says so too)."""
    hour = datetime.now(UTC).astimezone(IST).hour
    if reduce_only or lim.bad_hours_mode == "off" or hour not in lim.bad_hour_set():
        return None
    return {"mode": lim.bad_hours_mode, "hour": hour}


@router.patch("/orders/{order_id}")
async def modify_order(
    order_id: int,
    body: ModifyBody,
    resp: Response,
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    if body.size is not None:
        notional = await _order_notional(c, body.symbol, body.size, body.limit_price)
        if _stepup_needed(c, notional, False):
            c.require_stepup(f"an order of {notional:.0f} USD notional")
    return await _submit(
        c,
        resp,
        Action.MODIFY,
        body.symbol,
        wait_s,
        order_id=order_id,
        size=body.size,
        limit_price=body.limit_price,
        stop_price=body.stop_price,
    )


@router.delete("/orders/{order_id}")
async def cancel_order(
    order_id: int,
    resp: Response,
    symbol: str = Query(...),
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    if await _is_protecting_stop(c, symbol, order_id):
        c.require_stepup("removing the stop-loss of an open position")
    return await _submit(c, resp, Action.CANCEL, symbol, wait_s, order_id=order_id)


async def _is_protecting_stop(c: Ctx, symbol: str | None, order_id: int | None) -> bool:
    """This cancel (one order, or all of a symbol) takes the stop-loss off an open position:
    more risk, so it needs step-up. Moving a stop does not; the kill switch never does."""
    row = await c.st.pool.fetchrow(
        "SELECT 1 FROM orders o JOIN positions p ON p.symbol = o.symbol AND p.size <> 0"
        " WHERE ($1::text IS NULL OR o.symbol = $1) AND ($2::bigint IS NULL OR o.id = $2)"
        " AND o.state IN ('open', 'pending') AND o.stop_order_type = 'stop_loss_order'"
        " AND o.stop_price IS NOT NULL LIMIT 1",
        symbol.upper() if symbol else None,
        order_id,
    )
    return row is not None


@router.delete("/orders")
async def cancel_all(
    resp: Response,
    symbol: str | None = Query(None),
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    if await _is_protecting_stop(c, symbol, None):
        c.require_stepup("removing the stop-loss of an open position")
    return await _submit(c, resp, Action.CANCEL_ALL, symbol, wait_s)


# ------------------------------------------------------------------ positions


@router.post("/positions/close-all")
async def close_all(
    resp: Response,
    wait_s: float = Query(10.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    return await _submit(c, resp, Action.CLOSE_ALL, None, wait_s)


@router.post("/positions/{symbol}/close")
async def close_position(
    symbol: str,
    resp: Response,
    body: CloseBody | None = None,
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    pct = (body or CloseBody()).percent
    size = await c.st.pool.fetchval("SELECT size FROM positions WHERE symbol = $1", symbol.upper())
    why = split_refusal(int(size or 0), Decimal(pct))
    if why:  # e.g. 50 % of 1 contract: refused here, nothing is sent
        return {"status": "refused", "reject_reason": why}
    return await _submit(c, resp, Action.CLOSE_POSITION, symbol, wait_s, percent=pct)


@router.put("/positions/{symbol}/plan")
async def position_plan(
    symbol: str,
    body: PlanBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Trail stop / part profit on or off for an open position (also one opened on Delta's
    site). Trail off leaves the stop where it is: it only stops following the price."""
    sym = symbol.upper()
    size = await c.st.pool.fetchval("SELECT size FROM positions WHERE symbol = $1", sym)
    if not size:
        raise HTTPException(409, {"error": "no_position", "detail": f"No open {sym} position."})
    await _set_plan(c, sym, 1 if size > 0 else -1, body.trail, body.partial, seen_open=True)
    return {"symbol": sym, **body.model_dump(exclude_none=True)}


@router.post("/leverage")
async def set_leverage(
    body: LeverageBody,
    resp: Response,
    wait_s: float = Query(5.0, ge=0, le=15),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    c.require_stepup("changing leverage")
    return await _submit(c, resp, Action.SET_LEVERAGE, body.symbol, wait_s, leverage=body.leverage)


# ------------------------------------------------------------------ kill switch


@router.get("/kill-switch")
async def kill_state(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    k = await get_kill_state(c.st.pool)
    return {
        "active": k.active,
        "reason": k.reason,
        "changed_by": k.changed_by,
        "changed_at": k.changed_at,
    }


@router.post("/kill-switch")
async def kill_switch(body: KillBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Activating never requires step-up (PLAN.md §8). Releasing it does."""
    if body.active:
        st = await set_kill_state(c.st.pool, True, actor=c.actor, reason=body.reason, flatten=True)
        await c.st.bus.publish_json(CONTROL, "kill", {"reason": body.reason, "by": c.actor})
        await c.st.bus.publish_json(
            ALERTS,
            "kill.manual",
            {
                "severity": "critical",
                "by": c.actor,
                "reason": body.reason,
                "ip": c.ip,
            },
        )
    else:
        c.require_stepup("releasing the kill switch")
        st = await set_kill_state(c.st.pool, False, actor=c.actor, reason=body.reason)
        await c.st.bus.publish_json(
            ALERTS,
            "kill.released",
            {
                "severity": "important",
                "by": c.actor,
            },
        )
    return {"active": st.active, "reason": st.reason}


# ------------------------------------------------------------------ risk limits


@router.get("/risk-limits")
async def get_limits(
    symbol: str | None = None,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    return (await LimitStore(c.st.pool).load(symbol)).model_dump(mode="json")


RANKS = {"bad_hours_mode": ["off", "warn", "block"], "edge_guard": ["off", "alert", "pause"],
         "position_risk_mode": ["off", "warn", "block"]}  # fmt: skip


def _names(v: Any) -> set[str]:
    return {x.strip() for x in str(v or "").split(",") if x.strip()}


def _is_loosening(name: str, old: Any, new: Any) -> bool:
    """Lowering a numeric limit only makes trading safer (except the liquidation-distance
    minimum, where lowering is looser); any other change counts as loosening."""
    if name in ("min_liq_distance_pct", "min_stop_pct", "min_rr"):  # lower is looser
        return Decimal(str(new)) < Decimal(str(old))
    if name == "news_blackout_min":  # a shorter blackout (or none) is looser
        return Decimal(str(new)) < Decimal(str(old))
    if name in ("equity_notional_multiple", "daily_loss_pct", "breaker_losses",
                "breaker_daily_r"):  # fmt: skip
        # 0 = off (back to the fixed dollar limits, which may be looser): counts as loosening
        if Decimal(str(new)) == 0:
            return Decimal(str(old)) != 0
        return Decimal(str(old)) == 0 or Decimal(str(new)) > Decimal(str(old))
    if name == "order_trail_be_r":  # 0 = no break-even step: turning it off loosens
        if Decimal(str(new)) == 0:
            return Decimal(str(old)) != 0
        return Decimal(str(old)) != 0 and Decimal(str(new)) > Decimal(str(old))
    if name in ("reward_risk", "order_partial_pct"):  # how much profit to take adds no risk
        return False
    if name in RANKS:  # off < warn / alert < block / pause
        order = RANKS[name]
        return order.index(str(new)) < order.index(str(old)) if str(new) in order else True
    if name == "bad_hours":  # fewer guarded hours is looser
        return not parse_hours(str(new)) >= parse_hours(str(old))
    if name == "edge_guard_skip":  # leaving more strategies out is looser
        return not _names(old) >= _names(new)
    if name == "reward_risk":
        return False
    if name == "auto_bracket_alerts":  # only switching it off loosens
        return bool(old) and str(new).strip().lower() in ("false", "0", "no", "off", "")
    if name == "correlation_groups" and isinstance(old, dict) and isinstance(new, dict):
        return _groups_loosen(old, new)
    if name == "leave_external_positions":  # switching it ON takes protection away
        return not old and str(new).strip().lower() in ("true", "1", "yes", "on")
    if name in ("require_stop_loss", "auto_protect_positions", "trailing_stop",
                "my_trail_all", "my_partial_all", "daily_loss_at_stops"):  # fmt: skip
        return bool(old) and str(new).strip().lower() in ("false", "0", "no", "off", "")
    if isinstance(old, int | float | Decimal) or (isinstance(old, str) and _num(old)):
        return Decimal(str(new)) > Decimal(str(old))
    return bool(new != old)


def _groups_loosen(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Correlated groups: lowering a group's cap is tightening; raising it, removing a group or
    changing its symbols loosens. A new group only adds a limit."""
    for name, g in old.items():
        n = new.get(name)
        if not isinstance(n, dict) or not isinstance(g, dict):
            return True
        if sorted(n.get("symbols") or []) != sorted(g.get("symbols") or []):
            return True
        try:
            if Decimal(str(n.get("max_notional"))) > Decimal(str(g.get("max_notional"))):
                return True
        except ArithmeticError:
            return True
    return False


def _num(v: str) -> bool:
    try:
        Decimal(v)
    except ArithmeticError:
        return False
    return True


@router.put("/risk-limits")
async def put_limits(
    changes: dict[str, Any],
    symbol: str = Query("*"),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    unknown = set(changes) - FIELDS
    if unknown:
        raise HTTPException(422, {"error": "unknown_limits", "detail": sorted(unknown)})
    store = LimitStore(c.st.pool)
    current = (await store.load(None if symbol == "*" else symbol)).model_dump(mode="json")
    try:
        RiskLimits.model_validate({**current, **changes})
    except ValueError as e:
        raise HTTPException(422, {"error": "invalid_limits", "detail": str(e)}) from None
    if any(_is_loosening(k, current[k], v) for k, v in changes.items()):
        c.require_stepup("raising a risk limit")
    for k, v in changes.items():
        await store.set(k, v, actor=c.actor, scope=symbol)
    await c.audit("api.risk_limits", symbol, changes=changes)
    return (await store.load(None if symbol == "*" else symbol)).model_dump(mode="json")


# ------------------------------------------------------------------ size tiers


@router.get("/risk-profiles")
async def get_profiles(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The size tiers (500 to 5,000 contracts), which one is applied, and whether the global
    limits still match it (they don't after a limit was changed by hand)."""
    tiers, active, usd = await profiles.load_tiers(c.st.pool)
    current = (await LimitStore(c.st.pool).load(None)).model_dump(mode="json")
    tier = next((t for t in tiers if t["contracts"] == active), None)
    matches = tier is not None and all(_same(current[k], v) for k, v in tier["limits"].items())
    return {
        "active": active,
        "matches": matches,
        "usd_per_contract": round(float(usd), 2),
        "fields": profiles.FIELDS,
        "tiers": tiers,
    }


class ProfileBody(BaseModel):
    limits: dict[str, Any]


@router.put("/risk-profiles/{contracts}")
async def put_profile(
    contracts: int,
    body: ProfileBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Edit a tier. The applied tier's new values take effect at once (raising one asks for
    step-up, like any limit); other tiers only store them."""
    usd = await profiles.usd_per_contract(c.st.pool)
    try:
        limits = profiles.check(contracts, body.limits, usd)
    except ValueError as e:
        raise HTTPException(422, {"error": "invalid_tier", "detail": str(e)}) from None
    active = await c.st.pool.fetchval("SELECT contracts FROM risk_profile_active WHERE id = 1")
    if active == contracts:
        await _apply_tier(c, contracts, limits)
    await c.st.pool.execute(
        "INSERT INTO risk_profiles (contracts, limits, updated_by) VALUES ($1, $2::jsonb, $3)"
        " ON CONFLICT (contracts) DO UPDATE SET limits = $2::jsonb, updated_by = $3,"
        " updated_at = now()",
        contracts,
        json.dumps(limits),
        c.actor,
    )
    await c.audit("risk_profile.edit", str(contracts), limits=limits)
    return await get_profiles(c)


@router.post("/risk-profiles/{contracts}/apply")
async def apply_profile(contracts: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Use this tier for every future order: its values become the global risk limits."""
    tiers, _, _ = await profiles.load_tiers(c.st.pool)
    tier = next((t for t in tiers if t["contracts"] == contracts), None)
    if tier is None:
        raise HTTPException(404, {"error": "no_such_tier", "detail": "500 to 5000, steps of 500"})
    await _apply_tier(c, contracts, tier["limits"])
    return await get_profiles(c)


def _same(a: Any, b: Any) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except ArithmeticError:
        return str(a) == str(b)


async def _apply_tier(c: Ctx, contracts: int, limits: dict[str, Any]) -> None:
    store = LimitStore(c.st.pool)
    current = (await store.load(None)).model_dump(mode="json")
    changes: dict[str, Any] = {k: v for k, v in limits.items() if not _same(current.get(k), v)}
    # correlated groups (BTC + ETH) share the tier's total exposure, or they would refuse its
    # orders on their own smaller cap
    groups = current.get("correlation_groups") or {}
    capped = {
        name: {**g, "max_notional": limits["max_total_exposure"]} for name, g in groups.items()
    }
    if capped != groups:
        changes["correlation_groups"] = capped
    if any(_is_loosening(k, current[k], v) for k, v in changes.items()):
        c.require_stepup(f"switching to the {contracts:,}-contract risk tier (raises limits)")
    for k, v in changes.items():
        await store.set(k, v, actor=c.actor)
    await c.st.pool.execute(
        "UPDATE risk_profile_active SET contracts = $1, applied_by = $2, applied_at = now()"
        " WHERE id = 1",
        contracts,
        c.actor,
    )
    await c.audit("risk_profile.apply", str(contracts), changes=changes)
    await c.st.bus.publish_json(
        ALERTS,
        "risk.tier",
        {
            "severity": "important",
            "agent": "risk.tier",
            "title": f"Risk tier {contracts:,} contracts applied: future orders use its limits",
            "by": c.actor,
            "changed": ", ".join(sorted(changes)) or "nothing (already these limits)",
        },
    )


# ------------------------------------------------------------------ strategies (Phase 6)


def _strategy_row(r: Any) -> dict[str, Any]:
    """`paper_params` as the runner uses them: the live settings while there are none."""
    params = jload(r["params"])
    return dict(r) | {"params": params, "paper_params": jload(r["paper_params"]) or params}


def _active_params(r: Any, state: str) -> Any:
    """The settings the strategy trades with in `state` (as the strategy runner picks them)."""
    return (jload(r["paper_params"]) if state == "paper" else None) or jload(r["params"])


@router.get("/strategies")
async def strategies(c: Ctx = Depends(ctx)) -> list[dict[str, Any]]:  # noqa: B008
    rows = await c.st.pool.fetch(
        "SELECT s.*, t.state AS run, t.updated_at AS run_updated_at FROM strategies s"
        " LEFT JOIN strategy_state t ON t.name = s.name ORDER BY s.name"
    )
    symbols = c.st.settings.trade_symbol_list  # strategies trade only these
    checks = await longcheck.latest(c.st.pool)
    return [
        _strategy_row(r)
        | {
            "older": checks.get(r["name"]),
            "has_runner": r["name"] in STRATEGY_RUNNERS,
            "schema": strategy_schema(r["name"], symbols),
            "run": jload(r["run"]),
        }
        for r in rows
    ]


@router.get("/strategies/{name}/state")
async def strategy_state(name: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    r = await c.st.pool.fetchrow("SELECT * FROM strategies WHERE name = $1", name)
    if r is None:
        raise HTTPException(404, {"error": "unknown_strategy"})
    return _strategy_row(r)


def _sends_orders(state: str) -> bool:
    """Live states always send orders; Paper sends testnet orders, but on a live server it is
    simulated (no orders)."""
    if state in ("live_small", "live"):
        return True
    return state == "paper" and not live_environment()


def _strategy_symbol(name: str, params: Any) -> str:
    _, defaults = STRATEGY_SCHEMAS[name]
    return str({**defaults, **(params or {})}.get("symbol"))


@router.get("/strategies/{name}/events")
async def strategy_events(
    name: str,
    limit: int = Query(50, ge=1, le=500),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT ts, kind, detail FROM strategy_events WHERE name = $1 ORDER BY id DESC LIMIT $2",
        name,
        limit,
    )
    return [{"ts": r["ts"], "kind": r["kind"], "detail": jload(r["detail"])} for r in rows]


@router.put("/strategies/{name}/state")
async def put_strategy_state(
    name: str,
    body: StrategyStateBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    before = await c.st.pool.fetchrow("SELECT * FROM strategies WHERE name = $1", name)
    if before is None:
        raise HTTPException(404, {"error": "unknown_strategy"})
    # pausing only takes risk away: like the kill switch it never asks for a code
    if not (body.paused is True and body.state is None):
        c.require_stepup("changing strategy state")
    new_state = body.state or before["state"]
    new_paused = before["paused"] if body.paused is None else body.paused
    # one strategy per symbol among those that send real orders (Delta nets positions per
    # symbol); on a live server Paper is simulated in the bot ledger, so it never clashes
    if _sends_orders(new_state) and not new_paused and name in STRATEGY_SCHEMAS:
        symbol = _strategy_symbol(name, _active_params(before, new_state))
        others = await c.st.pool.fetch(
            "SELECT name, state, params, paper_params FROM strategies WHERE name <> $1"
            " AND NOT paused AND state = ANY($2::text[])",
            name,
            list(TRADING_STATES),
        )
        for o in others:
            if (
                _sends_orders(o["state"])
                and o["name"] in STRATEGY_SCHEMAS
                and _strategy_symbol(o["name"], _active_params(o, o["state"])) == symbol
            ):
                detail = f"{o['name']} already trades {symbol}: pause it or pick another symbol"
                raise HTTPException(409, {"error": "symbol_in_use", "detail": detail})
    r = await c.st.pool.fetchrow(
        "UPDATE strategies SET state = COALESCE($2, state), paused = COALESCE($3, paused),"
        " updated_at = now(), updated_by = $4 WHERE name = $1 RETURNING *",
        name,
        body.state,
        body.paused,
        c.actor,
    )
    await c.audit(
        "api.strategy_state",
        name,
        before={"state": before["state"], "paused": before["paused"]},
        after=body.model_dump(exclude_none=True),
    )
    return _strategy_row(r)


class StrategyParamsBody(BaseModel):
    params: dict[str, str | int | float | bool | list[str] | None] = Field(max_length=100)


STRATEGY_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
TRADING_STATES = ("paper", "live_small", "live")


def _checked_params(name: str, body: StrategyParamsBody, c: Ctx) -> dict[str, Any]:
    if not STRATEGY_NAME.match(name):
        raise HTTPException(422, {"error": "invalid_name"})
    for k, v in body.params.items():
        if len(k) > 40 or (isinstance(v, str) and len(v) > 200):
            raise HTTPException(422, {"error": "invalid_params", "detail": k[:40]})
        if isinstance(v, list) and (len(v) > 20 or any(len(x) > 40 for x in v)):
            raise HTTPException(422, {"error": "invalid_params", "detail": k[:40]})
    try:
        return validate_params(name, body.params, c.st.settings.trade_symbol_list)
    except InvalidParams as e:
        raise HTTPException(422, {"error": "invalid_params", "detail": str(e)}) from None


@router.put("/strategies/{name}/paper-params")
async def put_paper_params(
    name: str,
    body: StrategyParamsBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Save a strategy's PAPER settings only (what it trades with in the paper state). No step-up
    while paper is simulated; where paper sends testnet orders it asks, as before."""
    params = _checked_params(name, body, c)
    before = await c.st.pool.fetchrow("SELECT * FROM strategies WHERE name = $1", name)
    if before is None or name not in STRATEGY_SCHEMAS:
        raise HTTPException(404, {"error": "unknown_strategy"})
    if before["state"] == "paper" and _sends_orders("paper"):
        c.require_stepup("changing the settings of a paper strategy that sends testnet orders")
    r = await c.st.pool.fetchrow(
        "UPDATE strategies SET paper_params = $2::jsonb, paper_updated_at = now(),"
        " paper_updated_by = $3 WHERE name = $1 RETURNING *",
        name,
        jsonx.dumps(params).decode(),
        c.actor,
    )
    await c.audit(
        "api.strategy_paper_params", name, before=jload(before["paper_params"]), after=params
    )
    return _strategy_row(r)


@router.put("/strategies/{name}/params")
async def put_strategy_params(
    name: str,
    body: StrategyParamsBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Save a strategy's live settings (e.g. from the chart's indicator panel). A strategy that
    only feeds the chart (research / backtested) can be changed freely; once it trades
    (paper or live), a change needs step-up like any other strategy change."""
    params = _checked_params(name, body, c)
    before = await c.st.pool.fetchrow("SELECT * FROM strategies WHERE name = $1", name)
    if before is not None and before["state"] in TRADING_STATES:
        c.require_stepup(f"changing the settings of a {before['state']} strategy")
    r = await c.st.pool.fetchrow(
        "INSERT INTO strategies (name, params, updated_at, updated_by) VALUES ($1, $2::jsonb,"
        " now(), $3) ON CONFLICT (name) DO UPDATE SET params = EXCLUDED.params,"
        " updated_at = now(), updated_by = EXCLUDED.updated_by RETURNING *",
        name,
        jsonx.dumps(params).decode(),
        c.actor,
    )
    await c.audit(
        "api.strategy_params",
        name,
        before=jload(before["params"]) if before else None,
        after=params,
    )
    return _strategy_row(r)
