"""The stop alert: when the STRONG's stop passes the entry, then once per further first risk."""

import inspect
from datetime import UTC, datetime, timedelta

from engine.analysis import stopalert as S
from engine.common import alertroute, signaltext
from engine.common.mmformat import alert_message
from engine.common.trading.streams import ALERTS
from engine.tests.integration.test_tradebox import call

EX = {"stop0": "48042.5", "atr": str(820 / 1.5), "mult": 5, "after_r": 1, "be_r": 0}
T0 = datetime(2026, 12, 30, 15, 30, tzinfo=UTC)


async def bar(pool, minute, high, low):
    await pool.execute(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD','1m',false,$1,$2,$2,$3,$3,'t')",
        T0 + timedelta(minutes=minute), high, low,
    )  # fmt: skip


def at(minute):
    return T0 + timedelta(minutes=minute, seconds=30)


async def test_the_owners_trade(pg_pool, bus):
    await call(pg_pool, "s", T0, source="signal.strong", entry=48_862.5, stop=48_042.5,
               target=500_000, exits=EX)  # fmt: skip
    assert await S.check(pg_pool, bus, at(2)) == []  # no prices
    await bar(pg_pool, 5, 51_000, 50_900)  # the stop moved, but is still under the entry
    assert await S.check(pg_pool, bus, at(5)) == []
    await bar(pg_pool, 10, 51_720, 51_500)
    assert await S.check(pg_pool, bus, at(30)) == []  # the last price is too old
    assert await S.check(pg_pool, bus, at(10)) == ["BTCUSD"]
    assert await S.check(pg_pool, bus, at(11)) == []  # once
    await bar(pg_pool, 12, 52_300, 52_200)  # 580 further: less than the first risk
    assert await S.check(pg_pool, bus, at(12)) == []
    await bar(pg_pool, 13, 52_500, 52_400)
    assert await S.check(pg_pool, bus, at(13)) == ["BTCUSD"]
    await bar(pg_pool, 14, 54_000, 49_000)  # through its new stop in the same minute
    assert await S.check(pg_pool, bus, at(14)) == []
    first, second = [(k, d) for _, k, d in await bus.read(ALERTS)]
    kind, d = first
    assert kind == S.KIND and d["title"] == "🔒 BTC: the STRONG BUY's stop is now 48,986.7"
    assert "keeps 124.2 points before fees" in d["body"] and "If you took it by hand" in d["body"]
    assert "stop is now 49,766.7" in second[1]["title"]
    assert signaltext.body(kind, d) == d["body"]
    assert not await alertroute.kept(pg_pool, kind, d)  # reaches the phone with STRONG only on
    assert "No buy or sell suggested" in str(alert_message("important", kind, d["title"],
                                                           d["body"], d))  # fmt: skip


async def own(pool, size, stop=None):
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', $1, 48862, '{}')"
        " ON CONFLICT (symbol) DO UPDATE SET size = $1", size,
    )  # fmt: skip
    if stop:
        await pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, stop_price,"
            " size, state, raw) VALUES (1, 'manual', 'BTCUSD', 'sell', 'market_order',"
            " 'stop_loss_order', $1, 1, 'pending', '{}') ON CONFLICT (id) DO UPDATE SET"
            " stop_price = $1", stop,
        )  # fmt: skip


async def test_it_knows_the_owners_own_stop(pg_pool):
    s = {"side": "buy", "entry": 48_862.5, "stop0": 48_042.5, "stop": 48_986.7, "time": 1}

    async def says():
        return S.alert("BTCUSD", s, 49_500.0, *await S._own_stop(pg_pool, "BTCUSD", "buy"))["body"]

    await own(pg_pool, -1)
    assert "If you took it by hand" in await says()  # the other direction is another trade
    await own(pg_pool, 1)
    assert "no stop order of yours on Delta" in await says()
    await own(pg_pool, 1, 48_042.5)
    assert "still 48,042.5. To follow the plan, move it to 48,986.7." in await says()
    await own(pg_pool, 1, 49_100)
    assert "nothing to do" in await says()


async def test_a_failed_send_is_tried_again(pg_pool, bus, monkeypatch):
    await call(pg_pool, "s", T0, source="signal.strong", entry=48_862.5, stop=48_042.5,
               target=500_000, exits=EX)  # fmt: skip
    await bar(pg_pool, 10, 51_720, 51_500)

    async def boom(*a):
        raise ConnectionError

    with monkeypatch.context() as m:
        m.setattr(bus, "publish_json", boom)
        assert await S.check(pg_pool, bus, at(10)) == []
    assert await S.check(pg_pool, bus, at(11)) == ["BTCUSD"]


def test_sells_and_words_only():
    s = {"side": "sell", "entry": 50_000.0, "stop0": 50_300.0, "stop": 49_350.0, "time": 1}
    assert S.step(s) == 2 and S.step(s | {"stop": 50_100.0}) is None
    assert "SELL's stop is now 49,350.0" in S.alert("BTCUSD", s, 48_900.0, False, None)["title"]
    src = inspect.getsource(S)
    for w in ("OrderIntent", "order_intents", "UPDATE ", "INSERT ", "submit"):
        assert w not in src, w
