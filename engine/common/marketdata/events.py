"""Normalized market data and account events.

Timestamps are integer epoch microseconds (`*_us`), as Delta sends them. Prices and sizes are
Decimal. Events serialize to JSON for the Redis bus with `to_json`.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar

from engine.common import jsonx

RES_SECONDS: dict[str, int] = {
    "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200,
    "4h": 14400, "6h": 21600, "12h": 43200, "1d": 86400, "1w": 604800,
}  # fmt: skip


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(type(o))


@dataclass(frozen=True, slots=True)
class Event:
    KIND: ClassVar[str] = "event"

    def to_dict(self) -> dict[str, Any]:
        d = {f.name: getattr(self, f.name) for f in dataclasses.fields(self)}
        d["kind"] = self.KIND
        return d

    def to_json(self) -> bytes:
        return jsonx.dumps(self.to_dict(), default=_default)


# ------------------------------------------------------------------ public


@dataclass(frozen=True, slots=True)
class Trade(Event):
    KIND: ClassVar[str] = "trade"
    symbol: str
    price: Decimal
    size: Decimal
    buyer_role: str  # "maker" | "taker"
    ts_us: int  # trade time
    publish_ts_us: int | None = None


@dataclass(frozen=True, slots=True)
class BookTop(Event):
    KIND: ClassVar[str] = "book_top"
    symbol: str
    bid: Decimal | None
    bid_size: Decimal | None
    ask: Decimal | None
    ask_size: Decimal | None
    ts_us: int


@dataclass(frozen=True, slots=True)
class TickerUpdate(Event):
    KIND: ClassVar[str] = "ticker"
    symbol: str
    product_id: int | None
    mark_price: Decimal | None
    spot_price: Decimal | None
    best_bid: Decimal | None
    best_ask: Decimal | None
    open_interest: Decimal | None
    ts_us: int


@dataclass(frozen=True, slots=True)
class MarkPrice(Event):
    KIND: ClassVar[str] = "mark_price"
    symbol: str  # without the "MARK:" prefix
    price: Decimal
    ts_us: int


@dataclass(frozen=True, slots=True)
class Candle(Event):
    KIND: ClassVar[str] = "candle"
    symbol: str  # without "MARK:"; see is_mark
    resolution: str
    start_s: int  # candle start, epoch seconds
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None
    is_mark: bool = False
    ts_us: int | None = None
    closed: bool = False


@dataclass(frozen=True, slots=True)
class FundingRate(Event):
    KIND: ClassVar[str] = "funding_rate"
    symbol: str
    rate: Decimal  # percent per interval, as sent by Delta
    interval_s: int | None
    next_funding_us: int | None
    ts_us: int


@dataclass(frozen=True, slots=True)
class SystemStatus(Event):
    KIND: ClassVar[str] = "system_status"
    status: str
    event: str
    ts_us: int | None


@dataclass(frozen=True, slots=True)
class ProductUpdate(Event):
    KIND: ClassVar[str] = "product_update"
    event: str
    product_id: int | None
    symbol: str | None
    trading_status: str | None
    ts_us: int | None


@dataclass(frozen=True, slots=True)
class BookSnapshot(Event):
    KIND: ClassVar[str] = "book_snapshot"
    symbol: str
    seq: int
    bids: list[tuple[str, str]]
    asks: list[tuple[str, str]]
    ts_us: int


# ------------------------------------------------------------------ private


@dataclass(frozen=True, slots=True)
class OrderUpdate(Event):
    KIND: ClassVar[str] = "order_update"
    action: str  # create | update | delete
    reason: str | None
    symbol: str
    product_id: int | None
    order_id: int | None
    client_order_id: str | None
    side: str | None
    size: Decimal | None
    unfilled_size: Decimal | None
    state: str | None
    limit_price: Decimal | None
    average_fill_price: Decimal | None
    seq_no: int | None
    ts_us: int | None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PositionUpdate(Event):
    KIND: ClassVar[str] = "position_update"
    action: str
    symbol: str
    product_id: int | None
    size: Decimal
    entry_price: Decimal | None
    liquidation_price: Decimal | None
    margin: Decimal | None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MarginUpdate(Event):
    KIND: ClassVar[str] = "margin_update"
    asset_symbol: str
    balance: Decimal | None
    available_balance: Decimal | None
    blocked_margin: Decimal | None
    ts_us: int | None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Fill(Event):
    KIND: ClassVar[str] = "fill"
    symbol: str
    fill_id: str
    order_id: int | None
    client_order_id: str | None
    side: str
    size: Decimal
    price: Decimal
    role: str | None
    reason: str | None  # normal | adl | liquidation
    position_after: Decimal | None
    seq: int | None
    ts_us: int | None


@dataclass(frozen=True, slots=True)
class AccountSnapshot(Event):
    """Full state from the exchange: WS snapshot message or REST resync."""

    KIND: ClassVar[str] = "account_snapshot"
    channel: str  # orders | positions | wallet
    source: str  # ws | rest
    symbol: str | None
    rows: list[dict[str, Any]]
    seq_no: int | None = None
