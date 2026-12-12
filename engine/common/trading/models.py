"""Order intents: the only way anything (UI, CLI, strategy) asks for a trading action.

Intent -> Risk agent (approve / reject with reason) -> Execution agent -> Delta.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Action(StrEnum):
    PLACE = "place"
    MODIFY = "modify"
    CANCEL = "cancel"
    CANCEL_ALL = "cancel_all"
    CLOSE_POSITION = "close_position"
    CLOSE_ALL = "close_all"
    SET_LEVERAGE = "set_leverage"
    # stop-loss / take-profit for an OPEN POSITION (Delta POST /v2/orders/bracket): the
    # position guard adds them to positions that have none
    SET_POSITION_BRACKET = "set_position_bracket"


class Status(StrEnum):
    PENDING_RISK = "pending_risk"
    REJECTED = "rejected"
    APPROVED = "approved"
    SUBMITTING = "submitting"
    DONE = "done"
    FAILED = "failed"  # exchange refused, or verified not placed
    UNKNOWN = "unknown"  # outcome could not be determined; reconciliation will tell

    @property
    def final(self) -> bool:
        return self in (Status.REJECTED, Status.DONE, Status.FAILED, Status.UNKNOWN)


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"

    @property
    def sign(self) -> int:
        return 1 if self is Side.BUY else -1

    @property
    def opposite(self) -> Side:
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderKind(StrEnum):
    MARKET = "market"
    LIMIT = "limit"
    STOP_MARKET = "stop_market"
    STOP_LIMIT = "stop_limit"
    TAKE_PROFIT_MARKET = "take_profit_market"
    TAKE_PROFIT_LIMIT = "take_profit_limit"

    @property
    def has_limit_price(self) -> bool:
        return self in (OrderKind.LIMIT, OrderKind.STOP_LIMIT, OrderKind.TAKE_PROFIT_LIMIT)

    @property
    def is_stop(self) -> bool:
        return self not in (OrderKind.MARKET, OrderKind.LIMIT)


class TimeInForce(StrEnum):
    GTC = "gtc"
    IOC = "ioc"


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlaceParams(_Params):
    side: Side
    size: int = Field(gt=0)
    kind: OrderKind = OrderKind.LIMIT
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)
    trail_amount: Decimal | None = None
    stop_trigger_method: str | None = None  # mark_price | last_traded_price | spot_price
    time_in_force: TimeInForce = TimeInForce.GTC
    post_only: bool = False
    reduce_only: bool = False
    bracket_stop_loss_price: Decimal | None = Field(default=None, gt=0)
    bracket_stop_loss_limit_price: Decimal | None = Field(default=None, gt=0)
    bracket_take_profit_price: Decimal | None = Field(default=None, gt=0)
    bracket_take_profit_limit_price: Decimal | None = Field(default=None, gt=0)
    bracket_trail_amount: Decimal | None = None

    @model_validator(mode="after")
    def _check(self) -> PlaceParams:
        if self.kind.has_limit_price and self.limit_price is None:
            raise ValueError(f"{self.kind} order needs limit_price")
        if not self.kind.has_limit_price and self.limit_price is not None:
            raise ValueError(f"{self.kind} order must not have limit_price")
        if self.kind.is_stop and self.stop_price is None and self.trail_amount is None:
            raise ValueError(f"{self.kind} order needs stop_price or trail_amount")
        if not self.kind.is_stop and (self.stop_price or self.trail_amount):
            raise ValueError("stop_price/trail_amount only apply to stop/take-profit orders")
        if self.post_only and self.kind is not OrderKind.LIMIT:
            raise ValueError("post_only only applies to limit orders")
        if self.bracket_stop_loss_limit_price and not self.bracket_stop_loss_price:
            raise ValueError("bracket_stop_loss_limit_price needs bracket_stop_loss_price")
        if self.bracket_take_profit_limit_price and not self.bracket_take_profit_price:
            raise ValueError("bracket_take_profit_limit_price needs bracket_take_profit_price")
        return self

    @property
    def has_bracket(self) -> bool:
        return bool(
            self.bracket_stop_loss_price
            or self.bracket_take_profit_price
            or self.bracket_trail_amount
        )


class ModifyParams(_Params):
    order_id: int
    size: int | None = Field(default=None, gt=0)  # new TOTAL size
    limit_price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _check(self) -> ModifyParams:
        if self.size is None and self.limit_price is None and self.stop_price is None:
            raise ValueError("modify needs at least one of size, limit_price, stop_price")
        return self


class CancelParams(_Params):
    order_id: int | None = None
    client_order_id: str | None = None

    @model_validator(mode="after")
    def _check(self) -> CancelParams:
        if (self.order_id is None) == (self.client_order_id is None):
            raise ValueError("cancel needs exactly one of order_id or client_order_id")
        return self


class CancelAllParams(_Params):
    pass  # optional symbol is on the intent


class ClosePositionParams(_Params):
    percent: Decimal = Field(default=Decimal(100), gt=0, le=100)


class CloseAllParams(_Params):
    pass


class SetLeverageParams(_Params):
    leverage: Decimal = Field(gt=0)


class PositionBracketParams(_Params):
    stop_loss_price: Decimal | None = Field(default=None, gt=0)
    take_profit_price: Decimal | None = Field(default=None, gt=0)
    trigger_method: str = "mark_price"  # mark_price | last_traded_price | spot_price

    @model_validator(mode="after")
    def _check(self) -> PositionBracketParams:
        if self.stop_loss_price is None and self.take_profit_price is None:
            raise ValueError("a position bracket needs a stop-loss or a take-profit price")
        if self.trigger_method not in ("mark_price", "last_traded_price", "spot_price"):
            raise ValueError("trigger_method: mark_price, last_traded_price or spot_price")
        return self


PARAMS: dict[Action, type[_Params]] = {
    Action.PLACE: PlaceParams,
    Action.MODIFY: ModifyParams,
    Action.CANCEL: CancelParams,
    Action.CANCEL_ALL: CancelAllParams,
    Action.CLOSE_POSITION: ClosePositionParams,
    Action.CLOSE_ALL: CloseAllParams,
    Action.SET_LEVERAGE: SetLeverageParams,
    Action.SET_POSITION_BRACKET: PositionBracketParams,
}
NEEDS_SYMBOL = {
    Action.PLACE,
    Action.MODIFY,
    Action.CANCEL,
    Action.CLOSE_POSITION,
    Action.SET_LEVERAGE,
}


def new_client_order_id() -> str:
    return uuid.uuid4().hex  # 32 chars, Delta's max


class OrderIntent(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    origin: str = Field(min_length=1, max_length=64)
    action: Action
    symbol: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=128)
    client_order_id: str | None = None

    @model_validator(mode="after")
    def _check(self) -> OrderIntent:
        PARAMS[self.action].model_validate(self.params)  # raises on bad params
        if self.action in NEEDS_SYMBOL and not self.symbol:
            raise ValueError(f"{self.action} needs a symbol")
        if self.client_order_id is not None and len(self.client_order_id) > 32:
            raise ValueError("client_order_id max 32 chars")
        return self

    @classmethod
    def create(
        cls,
        origin: str,
        action: Action,
        symbol: str | None = None,
        idempotency_key: str | None = None,
        **params: Any,
    ) -> OrderIntent:
        clean = {k: v for k, v in params.items() if v is not None}
        coid = new_client_order_id() if action in (Action.PLACE, Action.CLOSE_POSITION) else None
        p = PARAMS[action].model_validate(clean)
        return cls(
            origin=origin,
            action=action,
            symbol=symbol,
            params=p.model_dump(mode="json", exclude_none=True),
            idempotency_key=idempotency_key,
            client_order_id=coid,
        )

    def typed(self) -> Any:
        return PARAMS[self.action].model_validate(self.params)
