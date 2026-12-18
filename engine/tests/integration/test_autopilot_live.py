"""A LIVE autopilot book on a real database: the entry goes out as an order intent (market +
bracket) through Risk -> Execution, the real fill sets R, break-even moves the stop on Delta
(MODIFY), the bracket's exit is journaled, a refused entry is recorded, the global trailing stop
leaves the position alone, and a losing streak puts the book back to paper."""

from datetime import datetime, timedelta

import pytest

import engine.agents.autopilot as ap
from engine.agents.autopilot import AutopilotAgent
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.common.trading.trail import TrailManager
from engine.tests.integration.test_autopilot_agent import NOW, candles, fake_signals, world

Q = "SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"


@pytest.fixture
def at_now(monkeypatch):
    _at(monkeypatch)


async def go_live(pool, proven=True):
    await pool.execute("UPDATE autopilot_books SET mode = 'off' WHERE symbol = 'XAUTUSD'")
    await pool.execute("UPDATE autopilot_books SET mode = 'live' WHERE symbol = 'BTCUSD'")
    if proven:  # live takes only setups proven in paper (or by the history replay)
        await pool.execute(
            "INSERT INTO autopilot_playbook (symbol, setup, state, trades, avg_r, reason)"
            " VALUES ('BTCUSD', 'idea', 'on', 25, 0.4, 'pays +0.40R a trade over 25 trades')"
        )


async def intents(pool, action):
    return await pool.fetch(
        "SELECT * FROM order_intents WHERE origin = 'autopilot' AND action = $1"
        " ORDER BY created_at",
        action,
    )


async def fill(pool, fid, coid, side, size, price, ts):
    await pool.execute(
        "INSERT INTO fills (fill_id, client_order_id, origin, symbol, side, size, price, ts)"
        " VALUES ($1, $2, 'autopilot', 'BTCUSD', $3, $4, $5, $6)",
        fid, coid, side, size, price, ts,
    )  # fmt: skip


async def position(pool, size, entry):
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', $1, $2, '{}')"
        " ON CONFLICT (symbol) DO UPDATE SET size = $1, entry_price = $2",
        size,
        entry,
    )


async def test_live_entry_fill_stop_move_and_bracket_exit(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    await go_live(pg_pool, proven=False)
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    agent = AutopilotAgent(pg_pool, bus)
    # a setup still learning in paper is not traded live
    what = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert "live takes only setups that are proven" in what, what
    assert await intents(pg_pool, "place") == []
    await go_live(pg_pool)
    what = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert what.startswith("opened LIVE BUY 10"), what
    [it] = await intents(pg_pool, "place")
    p = jsonx.loads(it["params"])
    assert p["side"] == "buy" and int(p["size"]) == 10 and p["kind"] == "market"
    assert float(p["bracket_stop_loss_price"]) == 99_500.0
    assert float(p["bracket_take_profit_price"]) > 100_000.0
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'autopilot'")
    assert t["mode"] == "live" and t["intent_id"] == it["id"] and t["filled_at"] is None
    assert t["runner_managed"] and 0 < float(t["risk_usd"]) <= 5.0  # within the book's $5
    # one trade per symbol: the same setup is not sent twice
    assert (await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())).startswith(
        "trade open"
    )
    # not yet through Risk / Execution: nothing happens
    assert await agent.manage() == []
    # Execution sends it; Delta fills it a little higher; the bracket stop is working
    await pg_pool.execute("UPDATE order_intents SET status = 'done' WHERE id = $1", it["id"])
    coid = it["client_order_id"]
    await fill(pg_pool, "f1", coid, "buy", 10, 100_010, NOW)
    await position(pg_pool, 10, 100_010)
    await pg_pool.execute(
        "INSERT INTO orders (id, symbol, origin, side, order_type, stop_order_type, size,"
        " stop_price, state, reduce_only, raw) VALUES (5001, 'BTCUSD', 'autopilot', 'sell',"
        " 'market_order', 'stop_loss_order', 10, 99500, 'open', true, '{}')"
    )
    assert await agent.manage() == []
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert t["filled_at"] is not None and float(t["entry"]) == 100_010.0
    # the global trailing stop leaves the autopilot's live position alone
    tm = TrailManager(pg_pool, bus)
    assert await tm._strategy_holds("BTCUSD")
    # price runs up: break-even moves the stop on Delta (MODIFY of the stop order)
    entry = 100_010.0
    up = [("BTCUSD", NOW + timedelta(minutes=i), entry + i * 100, entry + i * 100 + 60,
           entry + i * 100 - 60, entry + i * 100 + 50) for i in range(1, 9)]  # fmt: skip
    await candles(pg_pool, up)

    class _Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(minutes=10)

    monkeypatch.setattr(ap, "datetime", _Later)
    assert await agent.manage() == []
    mods = await intents(pg_pool, "modify")
    assert mods, "the stop was not moved"
    mp = jsonx.loads(mods[-1]["params"])
    assert int(mp["order_id"]) == 5001 and float(mp["stop_price"]) >= entry
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert float(t["stop_loss"]) >= entry and t["closed_at"] is None
    # Delta's bracket target fills: the position is gone, the close is journaled as tp
    tp = float(t["take_profit"])
    await pg_pool.execute("DELETE FROM positions")
    await fill(pg_pool, "f2", None, "sell", 10, tp, NOW + timedelta(minutes=9))
    [done] = await agent.manage()
    assert done["reason"] == "tp"
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert t["exit_reason"] == "tp" and t["closed_at"] is not None and float(t["r_mult"]) > 2
    assert not await tm._strategy_holds("BTCUSD")
    closes = [d for _, k, d in await bus.read(ALERTS) if k == "bot.close"]
    assert closes and "LIVE" in closes[-1]["title"].upper(), closes


async def test_live_refused_entry_busy_symbol_and_demote(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    await go_live(pg_pool)
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    agent = AutopilotAgent(pg_pool, bus)
    # the symbol already has a position (the owner's): no live entry
    await position(pg_pool, 3, 99_000)
    said = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert "(live): the symbol already has a position" in said, said
    assert await intents(pg_pool, "place") == []
    # the kill switch on: no live entry either
    await pg_pool.execute("DELETE FROM positions")
    monkeypatch.setattr(
        "engine.agents.autopilot.live.get_kill_state",
        _kill_on,
    )
    said = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert "kill switch" in said, said
    monkeypatch.undo()
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    _at(monkeypatch)
    # Risk refuses the entry: the trade is recorded as refused, the owner is told
    assert (await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())).startswith(
        "opened LIVE"
    )
    [it] = await intents(pg_pool, "place")
    await pg_pool.execute(
        "UPDATE order_intents SET status = 'rejected', reject_reason = 'order notional over the"
        " limit' WHERE id = $1",
        it["id"],
    )
    [done] = await agent.manage()
    assert done["reason"] == "refused"
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'autopilot'")
    assert t["result"] == "refused" and "notional" in t["note"] and t["r_mult"] is None
    kinds = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert any(k == "bot.refused" for k, _ in kinds), kinds
    # four live losses in a row: paused and back to paper, with a critical alert
    for i in range(4):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd, r_mult)"
            " VALUES ('live','autopilot','BTCUSD','buy',1,100,99,103,5,$1,$2,$2,'sl',-5,-1)",
            f"l{i}",
            NOW - timedelta(hours=5 - i),
        )
    await agent._streak("BTCUSD")
    book = await pg_pool.fetchrow(Q)
    assert book["mode"] == "paper" and book["paused_until"] is not None
    kinds = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert any(k == "autopilot.demote" and d["severity"] == "critical" for k, d in kinds), kinds


class _K:
    active = True


async def _kill_on(pool):
    return _K()


def _at(monkeypatch):
    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz else NOW.replace(tzinfo=None)

    monkeypatch.setattr(ap, "datetime", _DT)
