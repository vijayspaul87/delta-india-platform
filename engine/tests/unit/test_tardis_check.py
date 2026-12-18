"""The Tardis-vs-Delta accuracy check, without the network: trades become 1-minute candles by
exchange time, minutes are compared within a tick, and the verdict needs both the prices and
the volume to agree."""

from engine.scripts import tardis_check as tc


def trade(ts_s, px, amt, i):
    return {"timestamp": str(int(ts_s * 1_000_000)), "price": str(px), "amount": str(amt),
            "id": str(i)}  # fmt: skip


def test_trades_to_candles_and_compare():
    rows = [trade(60, 100, 2, 1), trade(70, 105, 1, 2), trade(65, 99, 1, 3), trade(119, 101, 3, 4),
            trade(120, 101.5, 5, 5)]  # fmt: skip
    t = tc.bars_from_trades(rows)
    b = t[60]
    assert (b.o, b.h, b.lo, b.c, b.v, b.n) == (100, 105, 99, 101, 7, 4)  # in time order
    assert t[120].o == 101.5 and len(t) == 2
    d = tc.bars_from_delta([
        {"time": 60, "open": 100, "high": 105, "low": 99, "close": 101, "volume": 7},
        {"time": 120, "open": 101.5, "high": 101.5, "low": 101.5, "close": 101.5, "volume": 5},
        {"time": 180, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1},
    ])  # fmt: skip
    r = tc.compare(t, d, tick=0.5)
    assert (r["common"], r["only_delta"], r["ohlc_match"], r["volume_ratio"]) == (2, 1, 1.0, 1.0)
    assert tc.verdict(r).startswith("ACCURATE")
    d[120].c = 103  # a close off by 1.5 (three ticks)
    r = tc.compare(t, d, tick=0.5)
    assert r["ohlc_match"] == 0.5 and r["worst"] == [("00:02", "c", 1.5)]
    assert tc.verdict(r).startswith("DIFFERENT")
    assert tc.verdict(tc.compare(t, {}, tick=0.5)).startswith("NO OVERLAP")
