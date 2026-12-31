"""The confirmation test: closed candles only, never repaints, alerts but never an order."""

import inspect
import re
from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import confirm as F
from engine.common import alertchart, alertroute, signaltext
from engine.common.mmformat import alert_message
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.strategies.ta import Bar
from engine.tests.integration.test_tradebox import call

DAY = 1_750_032_000  # 00:00 UTC
SINCE = DAY + 12 * 3600
EX = {"stop0": "49600", "atr": "1000", "mult": 5, "after_r": 1, "be_r": 0}


def path(after, side=1, days=2):
    """1m candles around 50,000: a slow trend up to SINCE, then `after(i)` points from there."""
    n0 = days * 1440
    out = []
    for i in range(-n0, 400):
        x = i * 0.05 + 3 * (i % 5 == 0) if i < 0 else after(i)
        y = 50_000 + side * x
        out.append(Bar(SINCE + 60 * i, y, y + 2, y - 2, y, 0.0))
    return out


def up(i):
    return -30 + max(0, i - 60) * 2.0  # a dip of 30, then the rally


def run(m1, now, side="buy", limit=60, level=60.0, stop=None):
    stop = stop or (49_600.0 if side == "buy" else 50_400.0)
    return F.decide(side, 50_000.0, stop, SINCE, level, limit, m1, now)


@pytest.mark.parametrize("side,d", [("buy", 1), ("sell", -1)])
def test_buy_and_its_mirror(side, d):
    m1 = path(up, d)
    assert run(m1, SINCE + 60 * 30, side).state == "watch"
    x = run(m1, SINCE + 60 * 300, side)
    assert x.state == "open" and x.entry and x.stop and x.at
    assert (x.entry - 50_000) * d > 0  # beyond the signal price, at a candle's close
    assert x.stop == 50_000 - d * 400  # the signal's own
    assert (x.at - DAY) % (7 * 60) == 0  # the chart's grid from 00:00 UTC


def test_nothing_repaints():
    """Whatever comes later, a decision made at a candle's close stays the same."""
    m1 = path(up)
    x = run(m1, SINCE + 60 * 300)
    assert run(m1, x.at) == x and run(m1, x.at - 1).state == "watch"  # not before it closed
    crash = [b if b.time < x.at else Bar(b.time, 1.0, 1.0, 1.0, 1.0, 0.0) for b in m1]
    assert run(crash, SINCE + 60 * 390) == x


def test_cancelled_by_the_stop_and_by_the_limit():
    m1 = path(lambda i: -30 - 5 * i)
    x = run(m1, SINCE + 60 * 300)
    assert (x.state, x.note) == ("cancelled", "its stop was hit first")
    assert x.at == SINCE + 60 * 74  # 1m precise: -30 - 5 x 74 - 2 is past -400
    flat = path(lambda i: -10)
    y = run(flat, SINCE + 60 * 390, limit=30)
    assert (y.state, y.seen, y.note) == ("cancelled", 30, "no confirmation in 30 candles")
    assert run(flat, SINCE + 60 * 390, limit=90).state == "watch"


def test_the_rsi_level_counts():
    m1 = path(up)
    first, later = run(m1, SINCE + 60 * 390, level=55), run(m1, SINCE + 60 * 390, level=95)
    assert first.at and later.at and later.at > first.at


def test_the_days_last_candle_is_shorter():
    m1 = [Bar(DAY + 60 * i, 1.0, 1.0, 1.0, 1.0, 0.0) for i in range(1430, 1450)]
    shut = [s for s, _ in F.closed(m1, DAY + 60 * 1450)[1]]
    assert DAY + 86400 in shut and DAY + 86400 + 420 in shut


async def store(pool, m1):
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD','1m',false,$1,$2,$3,$4,$5,'t')",
        [(datetime.fromtimestamp(b.time, UTC), b.open, b.high, b.low, b.close) for b in m1],
    )


async def test_the_whole_life_on_paper(pg_pool, bus):
    t0 = datetime.fromtimestamp(SINCE, UTC)
    at = lambda m: t0 + timedelta(minutes=m)  # noqa: E731
    # the rally ends after 200 minutes and falls through the new stop
    await store(pg_pool, path(lambda i: up(i) if i < 200 else 250 - (i - 200) * 10))
    await call(pg_pool, "s", t0, source="signal.strong", entry=50_000, stop=49_600,
               target=500_000, exits=EX)  # fmt: skip
    await pg_pool.execute("UPDATE market_calls SET confidence = 'high'")
    await F.set_settings(pg_pool, 60, 60, "t")
    await F.check(pg_pool, bus, at(10))
    b = await F.board(pg_pool, "BTCUSD", at(10))
    assert (b["watch"]["state"], b["watch"]["price"], b["watch"]["seen"]) == ("watch", 50_000, 2)
    assert "watching 50,000.0 for a BUY" in F.text(b)
    await F.set_settings(pg_pool, 70, 5, "t")  # the one that runs keeps its own limit
    await F.check(pg_pool, bus, at(100))
    b = await F.board(pg_pool, "BTCUSD", at(100))
    assert b["watch"]["state"] == "open" and b["watch"]["candles"] == 60
    assert b["settings"] == {"rsi": 70, "candles": 5}
    # a second STRONG while it runs is not watched: one at a time
    await call(pg_pool, "s2", at(180), source="signal.strong", entry=50_200, stop=49_800,
               target=500_000, exits=EX)  # fmt: skip
    await F.check(pg_pool, bus, at(191))
    await F.check(pg_pool, bus, at(390))
    b = await F.board(pg_pool, "BTCUSD", at(390))
    assert b["watch"]["state"] == "closed" and b["watch"]["r"] < -1  # the stop and the fees
    assert b["watch"]["exit"] == 49_600 and len(b["signals"]) == 1
    assert b["record"]["watched"] == 1 and b["record"]["closed"] == 1
    assert (await F.board(pg_pool, "BTCUSD", at(900)))["watch"] is None  # old news
    # one alert for the BUY, one for its end; no bot trade, no order intent
    msgs = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert [k for k, _ in msgs] == ["signal.confirm", "signal.result"]
    assert msgs[1][1]["title"].startswith("❌ ENDED · CONFIRMED BUY BTC from")
    assert msgs[1][1]["id"] == f"result:signal.confirm:{msgs[0][1]['id']}"
    for table in ("bot_trades", "order_intents", "orders"):
        assert await pg_pool.fetchval(f"SELECT count(*) FROM {table}") == 0  # noqa: S608
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "confirm_test", {"symbol": "BTCUSD"})
    assert ok and "a paper test: alerts, no orders" in text


async def test_held_waiting_and_old_signals_are_not_watched(pg_pool, bus):
    now = datetime.now(UTC)
    for aid, ago, review in (("held", 5, "hold: stretched"), ("old", 60, None)):
        await call(pg_pool, aid, now - timedelta(minutes=ago), source="signal.strong", exits=EX)
        await pg_pool.execute(
            "UPDATE market_calls SET confidence = 'high', review = $2 WHERE alert_id = $1",
            aid, review,
        )  # fmt: skip
    await F.check(pg_pool, bus, now)
    assert await pg_pool.fetchval("SELECT count(*) FROM confirm_watches") == 0


def test_it_writes_only_its_own_tables():
    src = inspect.getsource(F)
    assert set(re.findall(r"(?:INSERT INTO|UPDATE|DELETE FROM) (\w+)", src)) == {
        "confirm_settings", "confirm_watches"}  # fmt: skip
    for w in ("order_intents", "OrderIntent", "kill_switch", "bot_trades"):
        assert w not in src.split('"""', 2)[2], w


async def confirmed(pool, bus, end=390, at=190):
    """A STRONG BUY at 50,000 that is confirmed; checked `at` minutes after it."""
    t0 = datetime.fromtimestamp(SINCE, UTC)
    await store(pool, path(up)[: 2 * 1440 + end])
    await call(pool, "s", t0, source="signal.strong", entry=50_000, stop=49_600,
               target=500_000, exits=EX)  # fmt: skip
    await pool.execute("UPDATE market_calls SET confidence = 'high'")
    await F._start(pool, t0 + timedelta(minutes=5))
    await pool.execute("UPDATE confirm_watches SET candles = 60")
    return t0 + timedelta(minutes=at)


async def test_it_reaches_the_phone_with_its_words(pg_pool, bus):
    now = await confirmed(pg_pool, bus, at=100)
    await F.check(pg_pool, bus, now)
    [(_, kind, d)] = await bus.read(ALERTS)
    head = signaltext.headline(kind, d) or ""
    assert head.startswith("🟢 CONFIRMED BUY BTC at 50,") and head.endswith("(paper test)")
    assert " · stop 49,600.0" in head and "Already in" not in (signaltext.body(kind, d) or "")
    assert await alertroute.enabled(pg_pool) and not await alertroute.kept(pg_pool, kind, d)
    card = str(alert_message("important", kind, "t", "", d))
    assert "not proven better than STRONG" in card and "Paper test" in card
    assert (alertchart.spec(kind, d) or {})["m"] == 7
    d["already"] = "you have a live BUY open"
    assert "Already in: you have a live BUY open" in (signaltext.body(kind, d) or "")
    assert "**BUY now**" not in str(alert_message("important", kind, "t", "", d))


async def test_a_failed_send_is_tried_again_and_old_news_is_not_sent(pg_pool, bus, monkeypatch):
    now = await confirmed(pg_pool, bus, at=100)

    async def broken(*a, **k):
        raise ConnectionError

    with monkeypatch.context() as m:
        m.setattr(bus, "publish_json", broken)
        await F.check(pg_pool, bus, now)
    assert await pg_pool.fetchval("SELECT state FROM confirm_watches") == "watch"
    await F.check(pg_pool, bus, now + timedelta(hours=3))  # the server was away for hours
    assert await pg_pool.fetchval("SELECT state FROM confirm_watches") == "open"
    assert await bus.read(ALERTS) == []


async def test_the_stop_follows(pg_pool, bus):
    now = await confirmed(pg_pool, bus, at=390)
    await pg_pool.execute("UPDATE confirm_watches SET atr = 40")  # 5 x 40 behind the best price
    await F.check(pg_pool, bus, now)
    await F.check(pg_pool, bus, now)
    b = await F.board(pg_pool, "BTCUSD", now)
    assert b["watch"]["state"] == "open" and b["watch"]["stop_now"] > b["watch"]["entry"]
    assert b["watch"]["stop"] == 49_600
