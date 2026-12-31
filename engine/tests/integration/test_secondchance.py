"""The second chance: one new entry per running STRONG, off the phone when the owner is in."""

from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import secondchance as S
from engine.analysis import tradebox
from engine.common import alertroute, signaltext
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.tests.integration.test_tradebox import call

EX = {"stop0": "47000", "atr": "1000", "mult": 5, "after_r": 1, "be_r": 0}


def test_moment_needs_the_dip_and_the_way_back():
    q = [(900 * i, 1, 100.0 + i) for i in range(1, 60)]
    h4 = [(0, 1, 100.0)]
    dip = [(0, 1, 1.0), (3600 * 2, 0, 1.0), (3600 * 6, 1, 1.0)]
    assert S.moment(1, 100, q, dip, h4) == (3600 * 6, 124.0)
    assert S.moment(1, 100, q, dip[:1], h4) is None  # the 1h never dipped: no second chance
    assert S.moment(1, 100, q, dip[:2], h4) is None  # not back yet
    assert S.moment(1, 100, q, dip, [(0, 0, 1.0)]) is None  # the 4h trend is gone
    early = [(0, 1, 1.0), (3600, 0, 1.0), (3600 * 2, 1, 1.0)]
    assert S.moment(1, 100, q, early, h4) == (900 * 17, 117.0)  # not in the first 4 hours
    assert S.moment(-1, 100, q, dip, h4) is None  # nothing for the other side
    down = [(t, -1, p) for t, _, p in q]
    sell = [(0, -1, 1.0), (3600 * 2, 1, 1.0), (3600 * 6, -1, 1.0)]
    assert S.moment(-1, 100, down, sell, [(0, -1, 1.0)]) == (3600 * 6, 124.0)


@pytest.fixture
def now():
    return datetime.now(UTC).replace(microsecond=0)


async def running(pool, monkeypatch, now, ago=5):
    """A STRONG BUY from 20 h ago and a second chance `ago` minutes ago at 50,900."""
    await call(pool, "s", now - timedelta(hours=20), source="signal.strong", entry=50_000,
               stop=47_000, target=500_000, exits=EX)  # fmt: skip
    rows = [("BTCUSD", now - timedelta(hours=4 * i), 50_000, 50_500, 49_500, 50_000)
            for i in range(1, 80)]  # fmt: skip
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'4h',false,$2,$3,$4,$5,$6,'t')",
        rows,
    )
    at = int((now - timedelta(minutes=ago)).timestamp())
    monkeypatch.setattr(S, "moment", lambda *a: (at, 50_900.0))


async def sent(bus):
    return [d for _, k, d in await bus.read(ALERTS) if k == S.SOURCE]


async def test_sent_once_with_its_own_stop(pg_pool, bus, monkeypatch, now):
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []  # nothing runs
    await running(pg_pool, monkeypatch, now)
    assert await S.check(pg_pool, bus, ["BTCUSD", "XAUTUSD"], ALERTS, now) == ["BTCUSD"]
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []
    [d] = await sent(bus)
    assert (d["entry"], d["stop"], d["in_trade"]) == (50_900.0, 49_400.0, None)  # 1.5 x ATR 1000
    assert (signaltext.headline(S.SOURCE, d) or "").startswith("🟢 SECOND CHANCE BUY BTC at 50,900")
    assert "no target" in (signaltext.body(S.SOURCE, d) or "")
    assert not await alertroute.kept(pg_pool, S.SOURCE, d)
    b = await tradebox.box(pg_pool, "BTCUSD", now)
    assert b and b["entry"] == 50_000 and b["again"]["entry"] == 50_900
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "trade_box", {"symbol": "BTCUSD"})
    assert ok and "Second chance to enter" in text and "stop 49,400.0" in text


async def test_an_old_moment_is_not_sent(pg_pool, bus, monkeypatch, now):
    await running(pg_pool, monkeypatch, now, ago=45)
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []


@pytest.mark.parametrize("strong_only", [True, False])
async def test_in_the_app_only_when_the_owner_is_in(pg_pool, bus, monkeypatch, now, strong_only):
    await running(pg_pool, monkeypatch, now)
    await pg_pool.execute("UPDATE alert_route SET strong_only = $1", strong_only)
    await pg_pool.execute("INSERT INTO positions (symbol, size, raw) VALUES ('BTCUSD', 5, '{}')")
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == ["BTCUSD"]
    [d] = await sent(bus)
    assert d["in_trade"] == "you have a live BUY open"
    assert await alertroute.kept(pg_pool, S.SOURCE, d)
    assert alertroute.kept_note(d) == {"app": "skipped: you have a live BUY open"}


async def test_a_waiting_entry_counts_a_stop_does_not(pg_pool):
    async def order(i, stop=None, reduce=False, state="open", sym="BTCUSD"):
        await pg_pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, size,"
            " state, reduce_only, raw) VALUES ($1,'manual',$5,'buy','limit_order',$2,1,$4,$3,'{}')",
            i, stop, reduce, state, sym,
        )  # fmt: skip

    await order(1, stop="stop_loss_order", reduce=True)
    await order(2, state="cancelled")
    await order(3, sym="XAUTUSD")
    assert await S.in_trade(pg_pool, "BTCUSD") is None
    await order(4)
    assert await S.in_trade(pg_pool, "BTCUSD") == "your BUY order is waiting"


async def test_a_failed_send_is_tried_again(pg_pool, bus, monkeypatch, now):
    await running(pg_pool, monkeypatch, now)
    real = bus.publish_json

    async def boom(*a):
        raise ConnectionError

    monkeypatch.setattr(bus, "publish_json", boom)
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == []
    monkeypatch.setattr(bus, "publish_json", real)
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == ["BTCUSD"]


async def test_held_when_its_own_record_loses(pg_pool, bus, monkeypatch, now):
    from types import SimpleNamespace

    from engine.analysis import alertlearn

    async def guard(_pool):
        return SimpleNamespace(why=lambda *a: "it loses on BTC")

    monkeypatch.setattr(alertlearn, "guard", guard)
    await running(pg_pool, monkeypatch, now)
    assert await S.check(pg_pool, bus, ["BTCUSD"], ALERTS, now) == [] == await sent(bus)
    row = await pg_pool.fetchrow(
        "SELECT review, exits FROM market_calls WHERE source = $1", S.SOURCE
    )
    assert row["review"] == "hold: it loses on BTC" and row["exits"]  # still graded
    b = await tradebox.box(pg_pool, "BTCUSD", now)
    assert b and b["again"] is None
