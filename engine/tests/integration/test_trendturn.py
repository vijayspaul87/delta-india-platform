"""The reversal notice: a closed 4h candle against the running STRONG, once per trade."""

from datetime import UTC, datetime, timedelta

from engine.analysis import tradebox, trendturn
from engine.common import alertroute, signaltext
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.tests.integration.test_tradebox import call

EX = {"stop0": "47000", "atr": "2000", "mult": 5, "after_r": 1, "be_r": 0}
H4 = timedelta(hours=4)


async def fours(pool, last, step, n=80, end=50_000.0):
    """n 4h candles, the last one starting at `last`, moving `step` each and ending at `end`."""
    rows = []
    for i in range(n):
        p = end - step * (n - 1 - i)
        rows.append(("BTCUSD", last - H4 * (n - 1 - i), p, p + 20, p - 20, p))
    await pool.execute("DELETE FROM candles WHERE resolution = '4h'")
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'4h',false,$2,$3,$4,$5,$6,'t')",
        rows,
    )


async def test_one_notice_when_a_closed_candle_turns(pg_pool, bus):
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    said = lambda: trendturn.check(pg_pool, bus, ["BTCUSD", "XAUTUSD"], ALERTS, now)  # noqa: E731
    await fours(pg_pool, now - H4, -50)
    assert await said() == []  # down, but no trade runs
    await call(pg_pool, "s", now - timedelta(hours=20), source="signal.strong", entry=51_000,
               stop=47_000, target=500_000, exits=EX)  # fmt: skip
    await fours(pg_pool, now - H4, 50)
    assert await said() == []  # still up
    b = await tradebox.box(pg_pool, "BTCUSD", now)
    assert b and b["turned"] is False
    # the candle that is still forming does not count
    await fours(pg_pool, now - H4, 50, end=60_000)
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD','4h',false,$1,40000,40000,40000,40000,'t')",
        now,
    )
    assert await said() == []
    await fours(pg_pool, now - 4 * H4, -50)
    assert await said() == []  # candles too old to say anything
    await fours(pg_pool, now - H4, -50)
    assert await said() == ["BTCUSD"]
    assert await said() == []  # once per trade
    [(_, kind, d)] = [x for x in await bus.read(ALERTS) if x[1] == trendturn.KIND]
    assert d["title"] == "⚠️ BTC: the 4h trend turned down, the STRONG BUY is still running"
    assert "from 51,000.0: -1,000.0 points at 50,000.0. Its stop is 47,000.0." in d["body"]
    assert signaltext.body(kind, d) == d["body"]
    assert "No buy or sell suggested" in (signaltext.no_call(kind) or "")
    assert not await alertroute.kept(pg_pool, kind, d)  # reaches the phone with STRONG only on
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "trade_box", {"symbol": "BTCUSD"})
    assert ok and "4h trend has turned against it" in text


async def test_a_turn_from_before_the_trade_is_not_news(pg_pool, bus):
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    await fours(pg_pool, now - H4 - timedelta(hours=1), -50)
    await call(pg_pool, "s", now - timedelta(minutes=30), source="signal.strong", stop=47_000,
               target=500_000, exits=EX)  # fmt: skip
    assert await trendturn.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []


async def test_a_notice_that_was_not_sent_is_tried_again(pg_pool, bus, monkeypatch):
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    await call(pg_pool, "s", now - timedelta(hours=20), source="signal.strong", side="sell",
               word="SELL", entry=49_000, stop=53_000, target=5_000,
               exits=EX | {"stop0": "53000"})  # fmt: skip
    await fours(pg_pool, now - H4, 50)
    real = bus.publish_json

    async def boom(*a):
        raise ConnectionError

    monkeypatch.setattr(bus, "publish_json", boom)
    assert await trendturn.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []
    monkeypatch.setattr(bus, "publish_json", real)
    assert await trendturn.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == ["BTCUSD"]
    d = trendturn.alert("BTCUSD", {"side": "sell", "entry": 49_000.0, "stop": 53_000.0,
                                   "time": 1}, 50_000.0)  # fmt: skip
    assert "turned up, the STRONG SELL" in d["title"] and "-1,000.0 points" in d["body"]
    assert "A STRONG BUY can come" in d["body"]
