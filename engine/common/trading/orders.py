"""Build Delta order request bodies from validated intent params.

Mapping verified against docs.delta.exchange (CreateOrderRequest / EditOrderRequest /
DeleteOrderRequest), 2026-12-10. Prices are rounded to the product tick and sent as strings.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from engine.common.products import Product
from engine.common.trading.models import ModifyParams, OrderKind, PlaceParams, Side

_KIND_MAP: dict[OrderKind, tuple[str, str | None]] = {
    OrderKind.MARKET: ("market_order", None),
    OrderKind.LIMIT: ("limit_order", None),
    OrderKind.STOP_MARKET: ("market_order", "stop_loss_order"),
    OrderKind.STOP_LIMIT: ("limit_order", "stop_loss_order"),
    OrderKind.TAKE_PROFIT_MARKET: ("market_order", "take_profit_order"),
    OrderKind.TAKE_PROFIT_LIMIT: ("limit_order", "take_profit_order"),
}


def round_to_tick(price: Decimal, product: Product) -> Decimal:
    tick = product.tick_size
    if not tick:
        return price
    return (price / tick).quantize(Decimal(1)) * tick


def _px(price: Decimal | None, product: Product) -> str | None:
    return None if price is None else format(round_to_tick(price, product).normalize(), "f")


def place_body(p: PlaceParams, product: Product, client_order_id: str) -> dict[str, Any]:
    order_type, stop_type = _KIND_MAP[p.kind]
    body: dict[str, Any] = {
        "product_id": product.id,
        "product_symbol": product.symbol,
        "size": p.size,
        "side": p.side.value,
        "order_type": order_type,
        "time_in_force": p.time_in_force.value,
        "post_only": p.post_only,
        "reduce_only": p.reduce_only,
        "client_order_id": client_order_id,
    }
    optional: dict[str, Any] = {
        "limit_price": _px(p.limit_price, product),
        "stop_order_type": stop_type,
        "stop_price": _px(p.stop_price, product),
        "trail_amount": None if p.trail_amount is None else str(p.trail_amount),
        "stop_trigger_method": p.stop_trigger_method,
        "bracket_stop_loss_price": _px(p.bracket_stop_loss_price, product),
        "bracket_stop_loss_limit_price": _px(p.bracket_stop_loss_limit_price, product),
        "bracket_take_profit_price": _px(p.bracket_take_profit_price, product),
        "bracket_take_profit_limit_price": _px(p.bracket_take_profit_limit_price, product),
        "bracket_trail_amount": (
            None if p.bracket_trail_amount is None else str(p.bracket_trail_amount)
        ),
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    return body


def edit_body(m: ModifyParams, product: Product, current_size: int) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": m.order_id,
        "product_id": product.id,
        "product_symbol": product.symbol,
        # Delta requires size on edit: the order's total size after the edit.
        "size": m.size if m.size is not None else current_size,
    }
    if m.limit_price is not None:
        body["limit_price"] = _px(m.limit_price, product)
    if m.stop_price is not None:
        body["stop_price"] = _px(m.stop_price, product)
    return body


class CannotSplit(ValueError):
    """A partial close that would close the whole position (e.g. 50 % of 1 contract)."""


def split_refusal(position_size: int, percent: Decimal) -> str | None:
    """Why `percent` of this position cannot be closed on its own, or None. Contracts are
    whole numbers: 50 % of 1 contract rounds to the whole position, which is not what a
    partial close asked for."""
    n = abs(int(position_size))
    if percent >= 100 or n == 0:
        return None
    if max(1, int(n * percent / 100)) >= n:
        word = "contract" if n == 1 else "contracts"
        return (
            f"{percent.normalize():f}% of {n} {word} would close the whole position"
            " (contracts are whole numbers); use Close to close it all"
        )
    return None


def close_body(position_size: int, product: Product, percent: Decimal, coid: str) -> dict[str, Any]:
    """Reduce-only market order that closes `percent` of a position (rounded down, min 1). A
    partial close that would close everything is refused (CannotSplit)."""
    if position_size == 0:
        raise ValueError("no position to close")
    why = split_refusal(position_size, percent)
    if why:
        raise CannotSplit(why)
    qty = int(abs(position_size) * percent / 100)
    qty = max(1, min(qty, abs(position_size)))
    side = Side.SELL if position_size > 0 else Side.BUY
    return {
        "product_id": product.id,
        "product_symbol": product.symbol,
        "size": qty,
        "side": side.value,
        "order_type": "market_order",
        "reduce_only": True,
        "client_order_id": coid,
    }


def notional_usd(product: Product, size: int | Decimal, price: Decimal) -> Decimal:
    """Absolute notional in the quoting currency. Vanilla: size*cv*price; inverse: size*cv."""
    cv = product.contract_value or Decimal(1)
    notional_type = (product.model_extra or {}).get("notional_type", "vanilla")
    n = abs(Decimal(size)) * cv
    return n if notional_type == "inverse" else n * price
