"""Turn raw Delta WebSocket messages into typed events.

Field names follow docs.delta.exchange (read 2026-12-10) and were checked against live testnet
messages. `ob_updates` is not handled here: the OrderBook consumes those directly.
Unknown message types return an empty list.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from engine.common.marketdata.events import (
    AccountSnapshot,
    BookTop,
    Candle,
    Event,
    Fill,
    FundingRate,
    MarginUpdate,
    MarkPrice,
    OrderUpdate,
    PositionUpdate,
    ProductUpdate,
    SystemStatus,
    TickerUpdate,
    Trade,
)

log = logging.getLogger(__name__)

MARK_PREFIX = "MARK:"


def dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def req_dec(v: Any) -> Decimal:
    d = dec(v)
    if d is None:
        raise ValueError(f"expected a number, got {v!r}")
    return d


def _int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def strip_mark(symbol: str) -> tuple[str, bool]:
    if symbol.startswith(MARK_PREFIX):
        return symbol[len(MARK_PREFIX) :], True
    return symbol, False


def _list_get(seq: Any, i: int) -> Any:
    return seq[i] if isinstance(seq, list) and len(seq) > i else None


# ------------------------------------------------------------------ public


def _trades(m: dict[str, Any]) -> list[Event]:
    role = {"m": "maker", "t": "taker"}.get(m.get("r", ""), str(m.get("r")))
    return [
        Trade(
            symbol=m["sy"],
            price=req_dec(m["p"]),
            size=req_dec(m["s"]),
            buyer_role=role,
            ts_us=int(m["t"]),
            publish_ts_us=_int(m.get("ts")),
        )
    ]


def _ob_l1(m: dict[str, Any]) -> list[Event]:
    return [
        BookTop(
            symbol=m["sy"],
            bid=dec(m.get("bp")),
            bid_size=dec(m.get("bs")),
            ask=dec(m.get("ap")),
            ask_size=dec(m.get("as")),
            ts_us=int(m["ts"]),
        )
    ]


def _ticker(m: dict[str, Any]) -> list[Event]:
    out: list[Event] = []
    ts = int(m["ts"])
    for d in m.get("d") or []:
        q = d.get("q")
        out.append(
            TickerUpdate(
                symbol=d["s"],
                product_id=_int(d.get("i")),
                mark_price=dec(d.get("m")),
                spot_price=dec(m.get("sp")) if m.get("sy") == d["s"] else None,
                best_ask=dec(_list_get(q, 0)),
                best_bid=dec(_list_get(q, 2)),
                open_interest=dec(_list_get(d.get("oi"), 0)),
                ts_us=ts,
            )
        )
    return out


def _mark_price(m: dict[str, Any]) -> list[Event]:
    sym, _ = strip_mark(m["sy"])
    return [MarkPrice(symbol=sym, price=req_dec(m["p"]), ts_us=int(m["ts"]))]


def _candle(m: dict[str, Any]) -> list[Event]:
    sym, is_mark = strip_mark(m["sy"])
    cst = m.get("cst")  # candle start, µs. Present on the live feed, not in the docs sample.
    if cst is None:
        log.warning("candle without cst; dropped", extra={"symbol": m.get("sy")})
        return []
    return [
        Candle(
            symbol=sym,
            resolution=m["res"],
            start_s=int(cst) // 1_000_000,
            open=req_dec(m["o"]),
            high=req_dec(m["h"]),
            low=req_dec(m["l"]),
            close=req_dec(m["c"]),
            volume=dec(m.get("v")),
            is_mark=is_mark,
            ts_us=_int(m.get("ts")),
        )
    ]


def _funding(m: dict[str, Any]) -> list[Event]:
    return [
        FundingRate(
            symbol=m["sy"],
            rate=req_dec(m["fr"]),
            interval_s=_int(m.get("fi")),
            next_funding_us=_int(m.get("nfr")),
            ts_us=int(m["ts"]),
        )
    ]


def _system_status(m: dict[str, Any]) -> list[Event]:
    return [
        SystemStatus(
            status=str(m.get("status")), event=str(m.get("event")), ts_us=_int(m.get("timestamp"))
        )
    ]


def _product_updates(m: dict[str, Any]) -> list[Event]:
    p = m.get("product") or {}
    return [
        ProductUpdate(
            event=str(m.get("event")),
            product_id=_int(p.get("id")),
            symbol=p.get("symbol"),
            trading_status=p.get("trading_status"),
            ts_us=_int(m.get("timestamp")),
        )
    ]


# ------------------------------------------------------------------ private


def _orders(m: dict[str, Any]) -> list[Event]:
    if m.get("action") == "snapshot":
        meta = m.get("meta") or {}
        return [
            AccountSnapshot(
                channel="orders",
                source="ws",
                symbol=m.get("symbol"),
                rows=list(m.get("result") or []),
                seq_no=_int(meta.get("seq_no")),
            )
        ]
    return [
        OrderUpdate(
            action=str(m.get("action")),
            reason=m.get("reason") or None,
            symbol=m["symbol"],
            product_id=_int(m.get("product_id")),
            order_id=_int(m.get("order_id")),
            client_order_id=m.get("client_order_id") or None,
            side=m.get("side"),
            size=dec(m.get("size")),
            unfilled_size=dec(m.get("unfilled_size")),
            state=m.get("state"),
            limit_price=dec(m.get("limit_price")),
            average_fill_price=dec(m.get("average_fill_price")),
            seq_no=_int(m.get("seq_no")),
            ts_us=_int(m.get("timestamp")),
            raw=m,
        )
    ]


def _positions(m: dict[str, Any]) -> list[Event]:
    if m.get("action") == "snapshot":
        return [
            AccountSnapshot(
                channel="positions", source="ws", symbol=None, rows=list(m.get("result") or [])
            )
        ]
    return [
        PositionUpdate(
            action=str(m.get("action")),
            symbol=m["symbol"],
            product_id=_int(m.get("product_id")),
            size=req_dec(m.get("size", 0)),
            entry_price=dec(m.get("entry_price")),
            liquidation_price=dec(m.get("liquidation_price")),
            margin=dec(m.get("margin")),
            raw=m,
        )
    ]


def _margins(m: dict[str, Any]) -> list[Event]:
    return [
        MarginUpdate(
            asset_symbol=str(m.get("asset_symbol")),
            balance=dec(m.get("balance")),
            available_balance=dec(m.get("available_balance")),
            blocked_margin=dec(m.get("blocked_margin")),
            ts_us=_int(m.get("timestamp")),
            raw=m,
        )
    ]


def _user_trades_v2(m: dict[str, Any]) -> list[Event]:
    return [
        Fill(
            symbol=m["sy"],
            fill_id=str(m["f"]),
            order_id=_int(m.get("o")),
            client_order_id=m.get("c") or None,
            side=str(m["S"]),
            size=req_dec(m["s"]),
            price=req_dec(m["p"]),
            role=m.get("r"),
            reason=m.get("R"),
            position_after=dec(m.get("po")),
            seq=_int(m.get("se")),
            ts_us=_int(m.get("t")),
        )
    ]


_HANDLERS: dict[str, Callable[[dict[str, Any]], list[Event]]] = {
    "trades": _trades,
    "ob_l1": _ob_l1,
    "ticker": _ticker,
    "mark_price": _mark_price,
    "funding_rate": _funding,
    "system_status": _system_status,
    "product_updates": _product_updates,
    "orders": _orders,
    "positions": _positions,
    "margins": _margins,
    "v2/user_trades": _user_trades_v2,
}


def normalize(msg: dict[str, Any]) -> list[Event]:
    t = msg.get("type")
    if not isinstance(t, str):
        return []
    handler = _HANDLERS.get(t)
    if handler is None and t.startswith("candlestick_"):
        handler = _candle
    if handler is None:
        return []
    try:
        return handler(msg)
    except (KeyError, ValueError, TypeError) as e:
        log.warning("malformed message dropped", extra={"type": t, "error": repr(e)})
        return []
