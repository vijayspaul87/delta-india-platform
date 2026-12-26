"""Strategy runner: a trade's life through intents (Risk -> Execution), with the evaluation
replaced by a scripted one so each step can be checked exactly."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

import engine.agents.strategy_runner.agent as runner_mod
from engine.agents.setups.bot import no_target
from engine.agents.strategy_runner.agent import RunState, StrategyRunner, closed_bar_start
from engine.common import jsonx
from engine.common.products import ProductCache
from engine.common.trading.killswitch import set_kill_state
from engine.common.trading.state import add_wallet_snapshot
from engine.common.trading.streams import ALERTS
from engine.strategies.mtf import Evaluation, Signal

ETH = {
    "id": 1699, "symbol": "ETHUSD", "contract_value": "0.01", "tick_size": "0.05",
    "state": "live", "contract_type": "perpetual_futures", "notional_type": "vanilla",
}  # fmt: skip
DAY = datetime(2026, 12, 10, tzinfo=UTC)


def test_closed_bar_start():
    t = int(DAY.timestamp())
    # newest stored 1m candle at 00:16 (forming): the 15m bar 00:00-00:15 has closed
    assert closed_bar_start(t + 16 * 60, 15) == t
    assert closed_bar_start(t + 15 * 60, 15) == t  # first minute of the next bar
    assert closed_bar_start(t + 29 * 60, 15) == t


class Script:
    """Scripted evaluate(): per closed bar start -> (signal, trend, atr)."""

    def __init__(self):
        self.by_bar = {}

    def __call__(self, ltf, htf, p, zone=None):
        n = len(ltf)
        sig, trend, atr = self.by_bar.get(ltf[-1].time, (None, 1, 10.0))
        signals = [None] * n
        if sig is not None:
            signals[-1] = Signal(n - 1, *sig)
        return Evaluation([trend] * n, signals, [atr] * n)


@pytest.fixture
async def world(pg_pool, bus, monkeypatch):
    pool = pg_pool
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (1699, 'ETHUSD', 'perpetual_futures', 'live', 0.05, 0.01, $1::jsonb)",
        jsonx.dumps(ETH).decode(),
    )
    await add_wallet_snapshot(pool, [{"asset_symbol": "USD", "balance": "10000"}])
    params = {
        "symbol": "ETHUSD", "ltf_minutes": 15, "risk_pct": 0.5, "max_contracts": 50,
        "entry_mode": "limit", "limit_bars": 2, "trail_atr": 2.0, "trail_after_r": 1.0,
    }  # fmt: skip
    await pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false, params = $1::jsonb,"
        " paper_params = $1::jsonb WHERE name = 'mtf_trend'",
        jsonx.dumps(params).decode(),
    )
    script = Script()
    monkeypatch.setattr(runner_mod, "evaluate", script)
    monkeypatch.setattr(runner_mod, "warmup_minutes", lambda p: 0)  # tiny test histories
    pc = ProductCache()
    pc.load([ETH])
    clock = {"t": DAY.timestamp() + 16 * 60}
    r = StrategyRunner(pool, bus, products=pc, clock=lambda: clock["t"])
    return r, pool, script, clock


async def add_minutes(pool, start, minutes, price=3000.0, high=None):
    rows = []
    for i in range(minutes):
        ts = start + timedelta(minutes=i)
        h = high if (high is not None and i == minutes - 1) else price + 1
        for mark in (False, True):
            rows.append(("ETHUSD", mark, ts, Decimal(str(price)), Decimal(str(h)),
                         Decimal(str(price - 1)), Decimal(str(price))))  # fmt: skip
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1,'1m',$2,$3,$4,$5,$6,$7,1,'ws') ON CONFLICT DO NOTHING",
        rows,
    )


async def intents(pool):
    rows = await pool.fetch("SELECT * FROM order_intents ORDER BY created_at")
    return [(r["origin"], r["action"], jsonx.loads(r["params"])) for r in rows]


async def state(pool):
    raw = await pool.fetchval("SELECT state FROM strategy_state WHERE name = 'mtf_trend'")
    return RunState.load(raw)


async def events(pool):
    return [r["kind"] for r in await pool.fetch(
        "SELECT kind FROM strategy_events WHERE name = 'mtf_trend' ORDER BY id")]  # fmt: skip


async def done(pool, intent_id, order_id):
    await pool.execute(
        "UPDATE order_intents SET status = 'done', result = $2::jsonb WHERE id = $1",
        intent_id,
        jsonx.dumps({"order": {"id": order_id}}).decode(),
    )


async def set_position(pool, size):
    await pool.execute("DELETE FROM positions")
    if size:
        await pool.execute(
            "INSERT INTO positions (symbol, product_id, size, raw)"
            " VALUES ('ETHUSD', 1699, $1, '{}')",
            size,
        )


async def add_order(pool, oid, state="open", stop=None):
    await pool.execute(
        "INSERT INTO orders (id, origin, symbol, side, order_type, size, state, stop_price, raw)"
        " VALUES ($1, 'strategy:mtf_trend', 'ETHUSD', 'sell', 'market_order', 1, $2, $3, '{}')"
        " ON CONFLICT (id) DO UPDATE SET state = EXCLUDED.state",
        oid, state, stop,
    )  # fmt: skip


async def test_trade_life_entry_fill_stop_trail_exit(world):
    r, pool, script, _ = world
    bar0 = int(DAY.timestamp())
    # a long signal at the close of the 00:00 bar: price 3000, stop 2970 (30 USD)
    script.by_bar[bar0] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    ((origin, action, p),) = await intents(pool)
    # size: 0.5% of 10000 = 50 USD / (30 x 0.01) = 166 -> capped at 50 contracts
    assert origin == "strategy:mtf_trend" and action == "place"
    assert p["side"] == "buy" and p["size"] == 50 and p["kind"] == "limit"
    assert Decimal(p["limit_price"]) == 3000
    st = await state(pool)
    assert st.phase == "entry" and st.side == 1 and st.stop == 2970.0

    # filled: the protective stop goes on the exchange (reduce-only, mark-price trigger)
    await done(pool, st.entry_intent, 101)
    await add_order(pool, 101, state="closed")
    await set_position(pool, 50)
    await r.cycle()
    stop = (await intents(pool))[-1]
    assert stop[1] == "place" and stop[2]["kind"] == "stop_market" and stop[2]["reduce_only"]
    assert stop[2]["side"] == "sell" and Decimal(stop[2]["stop_price"]) == 2970
    assert stop[2]["stop_trigger_method"] == "mark_price"
    st = await state(pool)
    assert st.phase == "open" and st.size == 50
    await done(pool, st.stop_intent, 202)
    await add_order(pool, 202, stop=2970)

    # the next closed bar's high is 3041 (gain 41 >= 1R of 30): trail to 3041 - 2 x ATR 10.
    # (the 3050 high falls in the minute after, i.e. the still-forming bar: ignored)
    await add_minutes(pool, DAY + timedelta(minutes=17), 15, price=3040.0, high=3050.0)
    await r.cycle()
    trail = (await intents(pool))[-1]
    assert trail[1] == "modify" and trail[2]["order_id"] == 202
    assert Decimal(trail[2]["stop_price"]) == 3021
    assert (await state(pool)).stop == 3021.0

    # the trend turns: close the position
    bar2 = bar0 + 30 * 60
    script.by_bar[bar2] = (None, -1, 10.0)
    await add_minutes(pool, DAY + timedelta(minutes=32), 15, price=3020.0)
    await r.cycle()
    assert (await intents(pool))[-1][1] == "close_position"
    assert (await state(pool)).phase == "closing"

    # the close was refused (stale mark): it is sent again while the position is still there
    await pool.execute(
        "UPDATE order_intents SET status = 'rejected', updated_at = now() - interval '1 minute'"
        " WHERE action = 'close_position'"
    )
    await r.cycle()
    assert [i[1] for i in await intents(pool)].count("close_position") == 2

    # position gone: cancel the leftover stop, back to flat
    await set_position(pool, 0)
    await r.cycle()
    assert (await intents(pool))[-1][1] == "cancel"
    assert (await state(pool)).phase == "flat"
    assert await events(pool) == ["entry", "filled", "trail", "exit", "retry", "exit"]


async def test_unfilled_limit_is_cancelled_after_its_bars(world):
    r, pool, script, clock = world
    script.by_bar[int(DAY.timestamp())] = ((-1, "pullback", 3030.0, 0.0, 3000.0), -1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    st = await state(pool)
    await done(pool, st.entry_intent, 303)
    await add_order(pool, 303)
    clock["t"] += 2 * 15 * 60 + 1  # limit_bars = 2 bars of 15m
    await r.cycle()
    last = (await intents(pool))[-1]
    assert last[1] == "cancel" and last[2]["order_id"] == 303
    assert (await state(pool)).phase == "flat"


async def test_refused_stop_closes_the_position(world):
    r, pool, script, _ = world
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    st = await state(pool)
    await done(pool, st.entry_intent, 101)
    await set_position(pool, 50)
    await r.cycle()
    st = await state(pool)
    await pool.execute(
        "UPDATE order_intents SET status = 'rejected', reject_reason = 'test' WHERE id = $1",
        st.stop_intent,
    )
    await r.cycle()
    assert (await intents(pool))[-1][1] == "close_position"
    assert "error" in await events(pool)


async def test_no_entry_when_killed_paused_or_symbol_busy(world):
    r, pool, script, _ = world
    bar0 = int(DAY.timestamp())
    script.by_bar[bar0] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await set_kill_state(pool, True, actor="test", reason="test")
    await r.cycle()
    assert await intents(pool) == [] and await events(pool) == ["skip"]
    # another position already on the symbol (e.g. a webhook trade)
    await set_kill_state(pool, False, actor="test", reason="test")
    await pool.execute("DELETE FROM strategy_state")
    await set_position(pool, 3)
    await r.cycle()
    assert await intents(pool) == [] and (await events(pool))[-1] == "skip"
    # paused and flat: not looked at at all
    await pool.execute("DELETE FROM strategy_state")
    await set_position(pool, 0)
    await pool.execute("UPDATE strategies SET paused = true WHERE name = 'mtf_trend'")
    await r.cycle()
    assert await intents(pool) == []


async def test_no_entry_on_a_symbol_outside_trade_symbols(world):
    r, pool, script, _ = world
    r.symbols = ["BTCUSD"]  # TRADE_SYMBOLS=BTCUSD; this strategy is set to ETHUSD
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    assert await intents(pool) == [] and await events(pool) == []
    r.symbols = ["BTCUSD", "ETHUSD"]
    await r.cycle()
    assert [a for _, a, _ in await intents(pool)] == ["place"]


async def test_live_trade_is_recorded_in_the_ledger_and_breaker_pauses(world):
    r, pool, script, _ = world
    await pool.execute("UPDATE strategies SET state = 'live_small' WHERE name = 'mtf_trend'")
    bar0 = int(DAY.timestamp())
    script.by_bar[bar0] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    st = await state(pool)
    await done(pool, st.entry_intent, 101)
    await add_order(pool, 101, state="closed")
    await pool.execute("UPDATE orders SET average_fill_price = 3000.5 WHERE id = 101")
    await set_position(pool, 50)
    await r.cycle()
    t = await pool.fetchrow("SELECT * FROM bot_trades")
    assert t["runner_managed"] and t["size"] == 50 and float(t["entry"]) == 3000.5
    assert t["mode"] == "live"
    assert float(t["stop_loss"]) == 2970 and t["filled_at"] is not None
    assert no_target(t["entry"], t["take_profit"])  # rr 0: "none", never the entry itself
    # the exchange stop fills: position gone -> the ledger trade closes at that fill
    await pool.execute(
        "INSERT INTO fills (fill_id, symbol, side, size, price, ts)"
        " VALUES ('f1', 'ETHUSD', 'sell', 50, 2969, now())"
    )
    await set_position(pool, 0)
    await r.cycle()
    t = await pool.fetchrow("SELECT * FROM bot_trades")
    assert t["result"] == "sl" and float(t["exit_price"]) == 2969 and t["pnl_usd"] < 0
    # 4 losses today: the circuit breaker stops new entries and says so once (shorts here:
    # three lost longs would hit the side cooldown first)
    for i in range(3):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
            " VALUES ($1,'mtf_trend','ETHUSD','sell',1,3000,2970,3060,1,$2,now(),now(),'sl',-1)",
            t["mode"], f"x{i}",
        )  # fmt: skip
    script.by_bar[bar0 + 900] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY + timedelta(minutes=17), 15)
    await r.cycle()
    assert (await events(pool))[-1] == "skip" and (await state(pool)).phase == "flat"
    paused = [k for _, k, _ in await r.bus.read(ALERTS) if k == "strategy.paused"]
    assert paused == ["strategy.paused"]


async def test_no_entry_while_another_strategy_trades_the_symbol(world):
    """Testnet (Paper sends orders): Delta keeps one net position per symbol, so a strategy
    never enters while another one has an order or a position there."""
    r, pool, script, _ = world
    await pool.execute(
        "INSERT INTO strategy_state (name, state) VALUES ('ob_bands', $1::jsonb)",
        jsonx.dumps({"symbol": "ETHUSD", "phase": "entry", "paper": False}).decode(),
    )
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    assert await intents(pool) == [] and await events(pool) == ["skip"]
    why = await pool.fetchval("SELECT detail->>'why' FROM strategy_events WHERE kind = 'skip'")
    assert why == "ob_bands already has an order or position on ETHUSD"


async def test_no_entries_without_enough_history(world, monkeypatch):
    r, pool, script, _ = world
    monkeypatch.setattr(runner_mod, "warmup_minutes", lambda p: 60 * 24 * 16)  # 16 days
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)
    await r.cycle()
    assert await intents(pool) == []
    ev = await pool.fetchval("SELECT detail FROM strategy_events WHERE kind = 'skip'")
    assert "backfill" in jsonx.loads(ev)["why"]


async def test_health_carries_a_timestamp(world):
    """The dashboard marks an agent stale without `ts`."""
    r, *_ = world
    h = r.health()
    assert h["agent"] == "strategy_runner" and abs(h["ts"] - __import__("time").time()) < 5


async def paper_trade(pool):
    return await pool.fetchrow("SELECT * FROM bot_trades")


async def test_paper_on_a_live_server_runs_the_live_steps_simulated(world):
    """DELTA_ENV=production: a strategy in Paper never sends an order, but goes through the
    same steps as live: limit entry, fill, trailing stop on closed bars, stop hit."""
    r, pool, script, _ = world
    r.paper_is_simulated, r.paper_contracts = True, 1000
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)  # 00:00-00:16, the 00:00 bar has closed: signal
    await r.cycle()
    t = await paper_trade(pool)
    assert t["runner_managed"] and t["entry_kind"] == "limit" and t["filled_at"] is None
    # sized by risk like live (PAPER_CONTRACTS=1000 only caps it)
    assert (t["mode"], t["strategy"], t["side"], t["size"]) == ("paper", "mtf_trend", "buy", 50)
    assert float(t["risk_usd"]) == 15  # 30 x 50 x 0.01
    assert (await state(pool)).phase == "entry"
    await r.cycle()  # the 00:15 candle reaches 3000: filled
    assert (await paper_trade(pool))["filled_at"] is not None
    assert (await state(pool)).phase == "open"
    # price runs to 3050: the 00:15 bar closes, best 3051 -> trail 3051 - 2 x 10 = 3031
    await add_minutes(pool, DAY + timedelta(minutes=17), 15, price=3050.0)
    await r.cycle()
    assert float((await paper_trade(pool))["stop_loss"]) == 3031
    assert (await state(pool)).stop == 3031
    # back down through the trailed stop
    await add_minutes(pool, DAY + timedelta(minutes=32), 2, price=3020.0)
    await r.cycle()
    t = await paper_trade(pool)
    assert t["result"] == "trail" and float(t["exit_price"]) == 3031 and t["pnl_usd"] > 0
    assert (await state(pool)).phase == "flat"
    assert await intents(pool) == []  # no order at all, ever
    ev = await events(pool)
    assert ev[:3] == ["paper", "filled", "trail"] and ev[-1] == "exit"
    # the bot ledger leaves runner-managed trades alone
    from engine.agents.setups.bot import Bot

    assert await Bot(pool, r.bus).manage() == []


async def test_paper_limit_expires_and_trend_flip_exits_at_the_close(world):
    r, pool, script, clock = world
    r.paper_is_simulated = True
    script.by_bar[int(DAY.timestamp())] = ((1, "pullback", 2870.0, 0.0, 2900.0), 1, 10.0)
    await add_minutes(pool, DAY, 17)  # limit at 2900: never reached
    await r.cycle()
    clock["t"] += 3 * 900  # past limit_bars (2) x 15 min
    await r.cycle()
    t = await paper_trade(pool)
    assert t["result"] == "cancelled" and (await state(pool)).phase == "flat"
    # market entry, then the trend turns: closed at that bar's close (like a market order)
    await pool.execute("DELETE FROM bot_trades")
    await pool.execute(
        'UPDATE strategies SET params = params || \'{"entry_mode": "market"}\'::jsonb,'
        ' paper_params = paper_params || \'{"entry_mode": "market"}\'::jsonb'
    )
    script.by_bar[int(DAY.timestamp()) + 900] = ((1, "pullback", 2970.0, 0.0, 3000.0), 1, 10.0)
    await add_minutes(pool, DAY + timedelta(minutes=17), 15)
    await r.cycle()
    t = await paper_trade(pool)
    assert t["entry_kind"] == "market" and t["filled_at"] is not None
    script.by_bar[int(DAY.timestamp()) + 1800] = (None, -1, 10.0)
    await add_minutes(pool, DAY + timedelta(minutes=32), 15, price=3010.0)
    await r.cycle()
    t = await paper_trade(pool)
    assert t["result"] == "closed" and float(t["exit_price"]) == 3010
    assert "trend turned" in t["note"]


async def test_paper_trades_use_the_paper_settings(world, monkeypatch):
    """A paper strategy runs on paper_params; a live one keeps params (migration 0067)."""
    import json

    r, pool, _, _ = world
    seen = {}

    async def capture(name, p, st, active):
        seen[name] = p.trail_atr

    monkeypatch.setattr(r, "step", capture)
    await pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false, params = $1::jsonb,"
        " paper_params = $2::jsonb WHERE name = 'mtf_trend'",
        json.dumps({"trail_atr": 6.0}),
        json.dumps({"trail_atr": 9.0}),
    )
    await r.cycle()
    assert seen["mtf_trend"] == 9.0
    await pool.execute("UPDATE strategies SET state = 'live' WHERE name = 'mtf_trend'")
    await r.cycle()
    assert seen["mtf_trend"] == 6.0
