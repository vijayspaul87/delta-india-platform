"""Samples below are real testnet messages (2026-12-10) or doc samples where noted."""

from decimal import Decimal

from engine.common.marketdata.candles import CandleTracker
from engine.common.marketdata.events import (
    AccountSnapshot,
    BookTop,
    Candle,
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
from engine.common.marketdata.normalize import normalize


def one(msg):
    out = normalize(msg)
    assert len(out) == 1, out
    return out[0]


def test_trade():
    t = one(
        {
            "p": "48161.0",
            "r": "t",
            "s": 30.0,
            "sy": "BTCUSD",
            "t": 1796901157937759,
            "ts": 1796901158002547,
            "type": "trades",
        }
    )
    assert t == Trade(
        "BTCUSD", Decimal("48161.0"), Decimal("30.0"), "taker", 1796901157937759, 1796901158002547
    )


def test_ob_l1():
    b = one(
        {
            "ap": "48161.0",
            "as": "10535",
            "bp": "48160.5",
            "bs": "21809",
            "lts": 1796901156991730,
            "sy": "BTCUSD",
            "ts": 1796901157644130,
            "type": "ob_l1",
        }
    )
    assert isinstance(b, BookTop) and b.bid == Decimal("48160.5") and b.ask_size == 10535


def test_ticker():
    t = one(
        {
            "d": [
                {
                    "g": [None] * 5,
                    "i": 84,
                    "m": "48152.54180014",
                    "ohlc": [1, 2, 3, 4],
                    "oi": ["2213623", "0.0000"],
                    "q": ["48161", "10206", "48160.5", "21809", None],
                    "s": "BTCUSD",
                }
            ],
            "sp": "48188",
            "sy": "BTCUSD",
            "ts": 1796901160000000,
            "type": "ticker",
        }
    )
    assert isinstance(t, TickerUpdate)
    assert (t.product_id, t.best_ask, t.best_bid, t.spot_price) == (
        84,
        Decimal("48161"),
        Decimal("48160.5"),
        Decimal("48188"),
    )


def test_mark_price_strips_prefix():
    m = one(
        {"p": "48152.49534565", "sy": "MARK:BTCUSD", "ts": 1796901158354230, "type": "mark_price"}
    )
    assert m == MarkPrice("BTCUSD", Decimal("48152.49534565"), 1796901158354230)


def test_candle_uses_cst():
    c = one(
        {
            "c": 48184.5,
            "cst": 1796901180000000,
            "h": 48199.0,
            "l": 48148.0,
            "o": 48176.0,
            "res": "1m",
            "sy": "BTCUSD",
            "ts": 1796901223710310,
            "type": "candlestick_1m",
            "v": 7493.0,
        }
    )
    assert isinstance(c, Candle) and c.start_s == 1796901180 and c.close == Decimal("48184.5")
    assert not c.is_mark and not c.closed


def test_mark_candle_and_missing_cst():
    c = one(
        {
            "c": 1,
            "cst": 60_000_000,
            "h": 1,
            "l": 1,
            "o": 1,
            "res": "1m",
            "sy": "MARK:BTCUSD",
            "type": "candlestick_1m",
        }
    )
    assert c.is_mark and c.symbol == "BTCUSD" and c.volume is None
    assert (
        normalize(
            {"c": 1, "h": 1, "l": 1, "o": 1, "res": "1m", "sy": "BTCUSD", "type": "candlestick_1m"}
        )
        == []
    )


def test_funding_status_product():
    f = one(
        {
            "fi": 28800,
            "fr": 0.01,
            "nfr": 1796918400000000,
            "sy": "BTCUSD",
            "ts": 1796901204323417,
            "type": "funding_rate",
        }
    )
    assert isinstance(f, FundingRate) and f.rate == Decimal("0.01") and f.interval_s == 28800
    s = one(
        {
            "event": "snapshot",
            "status": "live",
            "timestamp": 1796699723436794,
            "type": "system_status",
        }
    )
    assert s == SystemStatus("live", "snapshot", 1796699723436794)
    p = one(
        {
            "type": "product_updates",
            "event": "market_disruption",  # docs sample
            "product": {"id": 17, "symbol": "NEOUSDQ", "trading_status": "disrupted_cancel_only"},
            "timestamp": 1561634049751430,
        }
    )
    assert isinstance(p, ProductUpdate) and p.trading_status == "disrupted_cancel_only"


def test_private_docs_samples():
    o = one(
        {
            "type": "orders",
            "action": "create",
            "reason": "",
            "symbol": "BTCUSD",
            "product_id": 27,
            "order_id": 1234,
            "client_order_id": "",
            "size": 100,
            "unfilled_size": 55,
            "average_fill_price": "8999.00",
            "limit_price": "9000.00",
            "side": "buy",
            "state": "open",
            "seq_no": 1,
            "timestamp": 1594105083998848,
        }
    )
    assert isinstance(o, OrderUpdate)
    assert o.client_order_id is None and o.reason is None and o.unfilled_size == 55
    snap = one(
        {
            "type": "orders",
            "action": "snapshot",
            "symbol": "BTCUSD",
            "meta": {"seq_no": 7},
            "result": [{"id": 1}],
            "success": True,
        }
    )
    assert snap == AccountSnapshot("orders", "ws", "BTCUSD", [{"id": 1}], 7)
    pos = one(
        {
            "type": "positions",
            "action": "update",
            "symbol": "BTCUSD",
            "product_id": 1,
            "size": -100,
            "margin": "0.0121",
            "entry_price": "3500.0",
            "liquidation_price": "3356.0",
        }
    )
    assert isinstance(pos, PositionUpdate) and pos.size == -100
    m = one(
        {
            "type": "margins",
            "asset_symbol": "BTC",
            "balance": "10",
            "available_balance": "9.385",
            "blocked_margin": "0.615",
            "timestamp": 1719397302569921,
        }
    )
    assert isinstance(m, MarginUpdate) and m.available_balance == Decimal("9.385")
    f = one(
        {
            "type": "v2/user_trades",
            "sy": "BTCUSD",
            "f": "1234-abcd",
            "R": "normal",
            "u": 1998,
            "o": 3283999,
            "S": "buy",
            "s": 190,
            "p": "17289.2",
            "po": 5,
            "r": "taker",
            "c": "GA123",
            "t": 1685794274866438,
            "se": 4,
        }
    )
    assert f == Fill(
        "BTCUSD",
        "1234-abcd",
        3283999,
        "GA123",
        "buy",
        Decimal(190),
        Decimal("17289.2"),
        "taker",
        "normal",
        Decimal(5),
        4,
        1685794274866438,
    )


def test_unknown_and_malformed():
    assert normalize({"type": "whatever"}) == []
    assert normalize({"no": "type"}) == []
    assert normalize({"type": "trades", "sy": "X"}) == []  # missing fields, dropped


def test_event_json_roundtrip():
    from engine.common import jsonx

    t = Trade("BTCUSD", Decimal("1.5"), Decimal("2"), "maker", 1)
    d = jsonx.loads(t.to_json())
    assert d == {
        "kind": "trade",
        "symbol": "BTCUSD",
        "price": "1.5",
        "size": "2",
        "buyer_role": "maker",
        "ts_us": 1,
        "publish_ts_us": None,
    }


def _c(start, close="1"):
    return Candle(
        "BTCUSD", "1m", start, Decimal(1), Decimal(2), Decimal(0), Decimal(close), Decimal(5)
    )


def test_candle_tracker_closes_on_next_start():
    tr = CandleTracker()
    assert tr.update(_c(60, "1")) is None
    assert tr.update(_c(60, "2")) is None
    closed = tr.update(_c(120, "3"))
    assert closed.start_s == 60 and closed.close == Decimal("2") and closed.closed
    assert tr.update(_c(60, "9")) is None  # late message ignored
    assert tr.current("BTCUSD", "1m").start_s == 120


def test_us_to_dt_is_exact():
    from engine.common.marketdata.store import us_to_dt

    for us in (1796901157937759, 1796901157999999, 1, 10**15 + 1):
        dt = us_to_dt(us)
        delta = dt - us_to_dt(0)
        assert delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds == us
