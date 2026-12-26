"""Pure pre-trade risk checks. No I/O: the Risk agent builds a RiskContext and calls evaluate().

Fail closed: if something needed for a check is missing (mark price, equity), the order is
rejected with a reason rather than waved through. Actions that only reduce risk (cancels,
reduce-only closes) are always allowed, including while the kill switch is active.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from engine.common.products import Product
from engine.common.trading.limits import RiskLimits
from engine.common.trading.models import (
    Action,
    ModifyParams,
    OrderIntent,
    OrderKind,
    PlaceParams,
    PositionBracketParams,
    SetLeverageParams,
    Side,
)
from engine.common.trading.orders import notional_usd
from engine.common.trading.report import IST, is_own

ACCOUNT_MAX_AGE_S = 120  # older account data than this: no new risk

RISK_REDUCING = {Action.CANCEL, Action.CANCEL_ALL, Action.CLOSE_POSITION, Action.CLOSE_ALL}


@dataclass(frozen=True, slots=True)
class PositionView:
    symbol: str
    size: int  # contracts, signed
    liquidation_price: Decimal | None = None
    entry_price: Decimal | None = None
    stop: Decimal | None = None  # its working stop-loss order (the farthest one), if any


@dataclass(frozen=True, slots=True)
class OpenOrderView:
    id: int
    symbol: str
    side: Side
    unfilled_size: int
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    reduce_only: bool = False


@dataclass(frozen=True, slots=True)
class MarkView:
    price: Decimal
    age_s: float


@dataclass(slots=True)
class RiskContext:
    kill_active: bool
    products: dict[str, Product]
    marks: dict[str, MarkView]
    positions: dict[str, PositionView]
    open_orders: list[OpenOrderView]
    equity_now: Decimal | None
    equity_day_start: Decimal | None
    orders_last_minute: int
    limits: RiskLimits
    limits_by_symbol: dict[str, RiskLimits] = field(default_factory=dict)
    now: datetime | None = None  # for the losing-hours check (tests set it)
    # age of the newest wallet snapshot: reconciliation writes one every cycle, so this is
    # how old the equity AND the positions Risk sees may be (None: no snapshot at all)
    account_age_s: float | None = None

    def limits_for(self, symbol: str | None) -> RiskLimits:
        return self.limits_by_symbol.get(symbol or "", self.limits)


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"check": self.name, "ok": self.ok, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    checks: tuple[Check, ...]

    @property
    def reason(self) -> str | None:
        failed = [f"{c.name}: {c.detail}" if c.detail else c.name for c in self.checks if not c.ok]
        return "; ".join(failed) or None

    def checks_json(self) -> list[dict[str, Any]]:
        return [c.as_dict() for c in self.checks]


def _decide(checks: list[Check]) -> RiskDecision:
    return RiskDecision(all(c.ok for c in checks), tuple(checks))


def evaluate(intent: OrderIntent, ctx: RiskContext) -> RiskDecision:
    if intent.action in RISK_REDUCING:
        return _decide([Check("risk_reducing", True, intent.action.value)])

    if intent.action is Action.SET_LEVERAGE:
        lim = ctx.limits_for(intent.symbol)
        lev = SetLeverageParams.model_validate(intent.params).leverage
        return _decide(
            [
                Check("kill_switch", not ctx.kill_active, "active" if ctx.kill_active else ""),
                Check("max_leverage", lev <= lim.max_leverage, f"{lev} > {lim.max_leverage}")
                if lev > lim.max_leverage
                else Check("max_leverage", True),
            ]
        )

    if intent.action is Action.SET_POSITION_BRACKET:
        return _evaluate_position_bracket(intent, ctx)

    if intent.action is Action.PLACE:
        p = PlaceParams.model_validate(intent.params)
        return _evaluate_order(
            ctx, intent.symbol or "", p.side, p.size, p.kind, p.limit_price, p.stop_price,
            p.reduce_only, exclude_order_id=None, is_new_order=True,
            stop_loss=p.bracket_stop_loss_price, trail=p.bracket_trail_amount,
            stop_exempt=intent.origin.startswith("strategy:"), own=is_own(intent.origin),
            take_profit=p.bracket_take_profit_price,
        )  # fmt: skip

    if intent.action is Action.MODIFY:
        m = ModifyParams.model_validate(intent.params)
        current = next((o for o in ctx.open_orders if o.id == m.order_id), None)
        if current is None or current.symbol != intent.symbol:
            return _decide([Check("order_exists", False, f"no open order {m.order_id}")])
        kind = OrderKind.LIMIT if current.limit_price is not None else OrderKind.MARKET
        if current.stop_price is not None:
            kind = (
                OrderKind.STOP_LIMIT if current.limit_price is not None else OrderKind.STOP_MARKET
            )
        return _evaluate_order(
            ctx, current.symbol, current.side,
            m.size if m.size is not None else current.unfilled_size, kind,
            m.limit_price if m.limit_price is not None else current.limit_price,
            m.stop_price if m.stop_price is not None else current.stop_price,
            current.reduce_only, exclude_order_id=current.id, is_new_order=False,
            stop_exempt=True,  # changing an order already placed
            grows=m.size is not None and m.size > current.unfilled_size,
        )  # fmt: skip

    return _decide([Check("known_action", False, str(intent.action))])


def _evaluate_order(
    ctx: RiskContext,
    symbol: str,
    side: Side,
    size: int,
    kind: OrderKind,
    limit_price: Decimal | None,
    stop_price: Decimal | None,
    reduce_only: bool,
    *,
    exclude_order_id: int | None,
    is_new_order: bool,
    stop_loss: Decimal | None = None,
    trail: Decimal | None = None,
    stop_exempt: bool = False,
    own: bool = False,
    take_profit: Decimal | None = None,
    grows: bool = True,  # False: a change to a resting order that does not make it bigger
) -> RiskDecision:
    lim = ctx.limits_for(symbol)
    checks: list[Check] = []
    add = checks.append

    product = ctx.products.get(symbol)
    if product is None:
        return _decide([Check("product_known", False, symbol)])
    state = (product.state or "live").lower()
    add(Check("product_live", state == "live", state if state != "live" else ""))

    pos = ctx.positions.get(symbol, PositionView(symbol, 0))
    reduces = reduce_only and pos.size != 0 and (pos.size > 0) != (side is Side.BUY)

    if ctx.kill_active and not reduces:
        add(Check("kill_switch", False, "active: only cancels and reduce-only closes allowed"))
        return _decide(checks)
    if reduce_only and not reduces:
        add(Check("reduce_only_reduces", False, f"position {pos.size}, side {side.value}"))

    # A missing or stale mark blocks new risk, but never a reduce-only close.
    mark = ctx.marks.get(symbol)
    closing = reduces and size <= abs(pos.size)
    if mark is None or mark.age_s > lim.max_mark_age_s:
        why = "missing" if mark is None else f"stale ({mark.age_s:.0f}s > {lim.max_mark_age_s}s)"
        if not closing:
            add(Check("mark_price", False, why))
            return _decide(checks)
        add(Check("mark_price", True, f"{why}; ignored for reduce-only"))
    else:
        add(Check("mark_price", True))

    # fat-finger band, applies to reduce-only too (a bad limit price can still hurt)
    for label, px in (("limit_price", limit_price), ("stop_price", stop_price)):
        if px is None or mark is None:
            continue
        dev = abs(px - mark.price) / mark.price * 100
        ok = dev <= lim.price_band_pct
        add(Check(f"price_band.{label}", ok, "" if ok else f"{dev:.2f}% from mark"))

    if closing:
        # Pure risk reduction: exposure, loss and rate limits do not apply.
        add(Check("risk_reducing", True, "reduce-only"))
        return _decide(checks)

    assert mark is not None
    # New risk on old account numbers (reconciliation stopped, Delta unreachable): refused.
    if ctx.account_age_s is not None and ctx.account_age_s > ACCOUNT_MAX_AGE_S:
        why = f"equity and positions are {ctx.account_age_s:.0f}s old (limit {ACCOUNT_MAX_AGE_S}s)"
        add(Check("account_data_fresh", False, why + ": reconciliation is not updating"))
    ref = limit_price or stop_price or mark.price
    long = side is Side.BUY
    if own and is_new_order and lim.bad_hours_mode == "block":
        hour = (ctx.now or datetime.now(UTC)).astimezone(IST).hour
        bad = hour in lim.bad_hour_set()
        why = f"{hour:02d}:00 IST is one of your losing hours (Risk page)" if bad else ""
        add(Check("bad_hours", not bad, why))
    if lim.require_stop_loss and not stop_exempt:
        if stop_loss is None and trail is None:
            add(Check("stop_loss_required", False, "add a bracket stop-loss to this order"))
        elif stop_loss is not None:
            ok = stop_loss < ref if long else stop_loss > ref
            side_word = "below" if long else "above"
            add(Check("stop_loss_required", ok, "" if ok else f"stop must be {side_word} {ref}"))
        else:
            add(Check("stop_loss_required", True, "trailing stop"))
    if stop_loss is not None and lim.min_stop_pct > 0 and not stop_exempt:
        dist = abs(ref - stop_loss) / ref * 100
        ok = dist >= lim.min_stop_pct
        why = "" if ok else f"stop {dist:.3f}% away < {lim.min_stop_pct}% (spread and noise hit it)"
        add(Check("min_stop_distance", ok, why))
    if stop_loss is not None and take_profit is not None and lim.min_rr > 0:
        risk_px, reward_px = (ref - stop_loss, take_profit - ref)
        if not long:
            risk_px, reward_px = -risk_px, -reward_px
        rr = reward_px / risk_px if risk_px > 0 else Decimal(0)
        ok = rr >= lim.min_rr
        why = "" if ok else f"reward : risk {rr:.2f} from {ref} < {lim.min_rr} (the move happened)"
        add(Check("min_reward_risk", ok, why))
    ok = size <= lim.max_order_size
    add(Check("max_order_size", ok, "" if ok else f"{size} > {lim.max_order_size}"))

    # dollar caps: fixed, or from the live equity (fail closed when it is unknown)
    order_cap, pos_cap, exp_cap = (
        lim.max_order_notional,
        lim.max_position_notional,
        lim.max_total_exposure,
    )
    group_cap: Decimal | None = None
    note = ""
    mult = lim.equity_notional_multiple
    if mult > 0:
        if ctx.equity_now is None or ctx.equity_now <= 0:
            add(Check("equity_limits", False, f"equity unknown for {lim.pnl_asset}"))
            return _decide(checks)
        base = ctx.equity_now * mult
        order_cap = base.quantize(Decimal("0.01"))
        pos_cap = (base * Decimal("1.2")).quantize(Decimal("0.01"))
        exp_cap = group_cap = (base * Decimal("1.5")).quantize(Decimal("0.01"))
        note = f" ({mult:g} x equity {ctx.equity_now:.2f})"

    px = limit_price or stop_price or mark.price
    order_notional = notional_usd(product, size, px)
    ok = order_notional <= order_cap
    detail = "" if ok else f"{order_notional:.2f} > {order_cap}{note}"
    add(Check("max_order_notional", ok, detail))

    # Worst case per symbol: position plus every open order on the same side plus this one.
    others = [o for o in ctx.open_orders if o.id != exclude_order_id and not o.reduce_only]
    same_side = sum(o.unfilled_size for o in others if o.symbol == symbol and o.side is side)
    worst = abs(pos.size + side.sign * (same_side + size))
    pos_notional = notional_usd(product, worst, mark.price)
    ok = pos_notional <= pos_cap
    detail = "" if ok else f"{pos_notional:.2f} > {pos_cap}{note}"
    add(Check("max_position_notional", ok, detail))

    def sym_exposure(sym: str) -> Decimal:
        prod, mk = ctx.products.get(sym), ctx.marks.get(sym)
        if prod is None or mk is None:
            return Decimal(0)
        p = ctx.positions.get(sym, PositionView(sym, 0)).size
        buys = sum(o.unfilled_size for o in others if o.symbol == sym and o.side is Side.BUY)
        sells = sum(o.unfilled_size for o in others if o.symbol == sym and o.side is Side.SELL)
        if sym == symbol:
            buys += size if side is Side.BUY else 0
            sells += size if side is Side.SELL else 0
        return notional_usd(prod, max(abs(p + buys), abs(p - sells)), mk.price)

    syms = set(ctx.positions) | {o.symbol for o in others} | {symbol}
    exposure = {s: sym_exposure(s) for s in syms}
    total = sum(exposure.values(), Decimal(0))
    ok = total <= exp_cap
    add(Check("max_total_exposure", ok, "" if ok else f"{total:.2f} > {exp_cap}{note}"))

    for name, group in lim.correlation_groups.items():
        members = set(group.get("symbols", []))
        if symbol not in members:
            continue
        g_total = sum((exposure.get(s, Decimal(0)) for s in members), Decimal(0))
        cap = group_cap if group_cap is not None else Decimal(str(group.get("max_notional", 0)))
        ok = g_total <= cap
        add(Check(f"correlation_group.{name}", ok, "" if ok else f"{g_total:.2f} > {cap}"))

    if lim.position_risk_mode == "block" and grows and not (stop_exempt and is_new_order):
        # (a strategy's entry carries no stop yet; its size is already held to 1 % of equity)
        if ctx.equity_now is None or ctx.equity_now <= 0:
            add(Check("position_risk", False, f"equity unknown for {lim.pnl_asset}"))
        else:
            resting = [o for o in others if o.symbol == symbol and o.side is side]
            held = position_risk(product, pos, lim) if (pos.size > 0) == long else Decimal(0)
            new = max(0, size - (abs(pos.size) if (pos.size > 0) != long else 0))
            at_stop = held + order_risk(product, new, ref, stop_loss, long, lim.default_stop_pct)
            for o in resting:
                at_stop += order_risk(product, o.unfilled_size, o.limit_price or o.stop_price
                                      or mark.price, None, long, lim.default_stop_pct)  # fmt: skip
            most = ctx.equity_now * lim.max_position_risk_pct / 100
            ok = at_stop <= most * RISK_SLACK
            why = "" if ok else (
                f"the {symbol} position would lose {at_stop:.2f} at its stop, more than"
                f" {lim.max_position_risk_pct}% of your account ({most:.2f})"
            )  # fmt: skip
            add(Check("position_risk", ok, why))

    if is_new_order:
        n_open = len(ctx.open_orders)
        ok = n_open < lim.max_open_orders
        add(Check("max_open_orders", ok, "" if ok else f"{n_open} open"))

    ok = ctx.orders_last_minute < lim.max_orders_per_minute
    add(Check("order_rate", ok, "" if ok else f"{ctx.orders_last_minute}/min"))

    if ctx.equity_now is None or ctx.equity_day_start is None:
        add(Check("daily_loss", False, f"equity unknown for {lim.pnl_asset}"))
    else:
        loss = ctx.equity_day_start - ctx.equity_now
        cap_loss = lim.max_daily_loss
        if lim.daily_loss_pct > 0:
            cap_loss = (ctx.equity_day_start * lim.daily_loss_pct / 100).quantize(Decimal("0.01"))
        ok = loss < cap_loss
        add(Check("daily_loss", ok, "" if ok else f"lost {loss:.2f} >= {cap_loss}"))
        if ok and lim.daily_loss_at_stops:
            at_stops = open_risk(ctx, lim) + order_risk(
                product, size, ref, stop_loss, long, lim.default_stop_pct
            )
            ok = loss + at_stops < cap_loss
            why = "" if ok else (
                f"lost {loss:.2f} + {at_stops:.2f} at the stops >= {cap_loss}"
            )  # fmt: skip
            add(Check("daily_loss_at_stops", ok, why))

    if pos.liquidation_price and pos.size != 0 and (pos.size > 0) == (side is Side.BUY):
        dist = abs(mark.price - pos.liquidation_price) / mark.price * 100
        ok = dist >= lim.min_liq_distance_pct
        add(Check("liquidation_distance", ok, "" if ok else f"{dist:.2f}% from liquidation"))

    return _decide(checks)


def order_risk(
    product: Product, size: int, ref: Decimal, stop: Decimal | None, long: bool,
    default_stop_pct: Decimal,
) -> Decimal:  # fmt: skip
    """What `size` contracts from `ref` lose at `stop` (USD); no stop: default_stop_pct."""
    if ref <= 0:
        return Decimal(0)
    dist = abs(ref - stop) if stop is not None else ref * default_stop_pct / 100
    if stop is not None and (stop > ref if long else stop < ref):
        dist = Decimal(0)  # a stop past the entry (in profit) loses nothing more
    return notional_usd(product, size, ref) * dist / ref


RISK_SLACK = Decimal("1.05")  # a size made for exactly the cap may fill a little worse


def position_risk(product: Product, pos: PositionView, lim: RiskLimits) -> Decimal:
    """What a position loses from its entry to its stop (USD); no stop: default_stop_pct."""
    if not pos.size or not pos.entry_price:
        return Decimal(0)
    return order_risk(product, abs(pos.size), pos.entry_price, pos.stop, pos.size > 0,
                      lim.default_stop_pct)  # fmt: skip


def open_risk(ctx: RiskContext, lim: RiskLimits) -> Decimal:
    """What every open position would lose from the mark to its stop (USD); a position with
    no stop counts default_stop_pct."""
    total = Decimal(0)
    for p in ctx.positions.values():
        prod, mk = ctx.products.get(p.symbol), ctx.marks.get(p.symbol)
        if prod is None or mk is None or p.size == 0:
            continue
        total += order_risk(prod, abs(p.size), mk.price, p.stop, p.size > 0, lim.default_stop_pct)
    return total


def _evaluate_position_bracket(intent: OrderIntent, ctx: RiskContext) -> RiskDecision:
    """A stop-loss / take-profit on an open position only reduces risk, so the kill switch
    and size limits do not apply; the prices must be on the right side of the mark (a stop
    above the mark of a long would close it at once)."""
    b = PositionBracketParams.model_validate(intent.params)
    sym = intent.symbol or ""
    pos = ctx.positions.get(sym)
    mark = ctx.marks.get(sym)
    checks = [Check("position_open", bool(pos and pos.size), "" if pos and pos.size else "flat")]
    if not (pos and pos.size) or mark is None:
        if mark is None:
            checks.append(Check("mark_price", False, "no mark price"))
        return _decide(checks)
    long = pos.size > 0
    if b.stop_loss_price is not None:
        ok = b.stop_loss_price < mark.price if long else b.stop_loss_price > mark.price
        checks.append(
            Check(
                "stop_loss_side",
                ok,
                "" if ok else f"stop {b.stop_loss_price} is not on the loss side of {mark.price}",
            )
        )
        if ok and pos.liquidation_price:
            safe = (
                b.stop_loss_price > pos.liquidation_price
                if long
                else b.stop_loss_price < pos.liquidation_price
            )
            checks.append(
                Check(
                    "stop_before_liquidation",
                    safe,
                    "" if safe else f"stop beyond liquidation {pos.liquidation_price}",
                )
            )
    if b.take_profit_price is not None:
        ok = b.take_profit_price > mark.price if long else b.take_profit_price < mark.price
        checks.append(
            Check(
                "take_profit_side",
                ok,
                ""
                if ok
                else f"target {b.take_profit_price} is not on the profit side of {mark.price}",
            )
        )
    return _decide(checks)
