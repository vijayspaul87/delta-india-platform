"""The self-improvement engine on a database: off by default, one change tested on new trades,
kept, used by the next paper trade, taken back when it does worse; never anything live."""

import json
from datetime import UTC, datetime, timedelta

from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot
from engine.analysis import evolve as E
from engine.analysis import evolve_rules as R
from engine.common.trading.streams import ALERTS
from engine.jarvis import changes
from engine.jarvis import tools as T
from engine.strategies.registry import WIDE_STRATEGY as W

T0 = datetime(2026, 1, 1, tzinfo=UTC)
IDEA = {"side": "buy", "entry": 50_000, "stop": 49_800, "target_2r": 50_400, "time": 1}
OWN = {"stop0": "99", "atr": "1", "mult": 1.0, "after_r": 1.0, "be_r": 0}


async def trade(pool, i, at, moves):
    """A finished trade from 100 at `at`, its price following `moves` hour by hour."""
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, trail, opened_at, filled_at, closed_at, result, r_mult)"
        " VALUES ('paper', $1, 'BTCUSD', 'buy', 1, 100, 99, 1000, 1, $2, $3::jsonb,"
        " $4::timestamptz, $4, $4::timestamptz + interval '5 hours', 'trail', 1)",
        W, f"t{i}", json.dumps(OWN), at,
    )  # fmt: skip
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source)"
        " VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 1, false, 'delta') ON CONFLICT DO NOTHING",
        [(at + timedelta(minutes=k + 1), p) for k, p in enumerate(moves)],
    )


# dips 1.2 behind its best on the way to +6: a trail of 1.5 rides it, the own trail of 1 is out
RIDE = [100, 101.5, 102.5, 101.3, 104, 106, 104, 98]


def ride(i):  # not all the same: a proof needs a spread to beat
    return [*RIDE[:5], 106 + i % 3, 104, 98]


# dips the same way, then falls: the wider trail only gives more back
FADE = [100, 101.5, 102.5, 101.3, 100.5, 98]


async def test_the_whole_loop(pg_pool, bus):
    pool = pg_pool
    await pool.execute("UPDATE strategies SET state = 'paper', paused = false WHERE name = $1", W)
    assert not await E.enabled(pool)
    assert await E.maybe_run(pool, bus, T0) is None  # off: nothing runs
    for i in range(10):
        await trade(pool, i, T0 + timedelta(hours=6 * i), RIDE)
    now = T0 + timedelta(days=5)
    assert await E.switch(pool, True, "user:o") and not await E.switch(pool, True, "user:o")
    said = await E.maybe_run(pool, bus, now)
    assert "now testing 'trailing stop further behind (1.5x)'" in said
    assert await E.maybe_run(pool, bus, now) is None  # once a day
    # under test: new trades still open with the bot's own exits
    assert await E.for_trade(pool, W, "buy", 100.0, OWN) is None

    for i in range(20):
        await trade(pool, 100 + i, now + timedelta(hours=1 + 6 * i), ride(i))
    now += timedelta(days=6)
    said = await E.maybe_run(pool, bus, now)
    t = await pool.fetchrow("SELECT * FROM evolve_trials")
    assert (
        "kept" in said and t["status"] == "watching" and (await E.exits_of(pool, W))["trail"] == 1.5
    )
    ex = await E.for_trade(pool, W, "buy", 100.0, OWN)
    assert ex["mult"] == 1.5 and ex["stop0"] == "99" and ex["base"]["mult"] == 1.0
    assert await E.for_trade(pool, "ob_bands", "buy", 100.0, OWN) is None

    # in use it does worse: back by itself, and not tried again soon
    for i in range(20):
        await trade(pool, 200 + i, now + timedelta(hours=1 + 6 * i), FADE)
    now += timedelta(days=6)
    assert "back" in await E.maybe_run(pool, bus, now)
    assert await E.exits_of(pool, W) == R.BASE
    said = await E.maybe_run(pool, bus, now + timedelta(days=1))
    assert "1.5x" not in said.split("\n")[0]
    assert await E.record(pool) == {"trail+": (0, 1)}
    titles = [d["title"] for _, k, d in await bus.read(ALERTS) if k == "jarvis.evolve"]
    assert [x.split(" · ")[0] for x in titles] == [
        "Paper improvement kept", "Paper improvement taken back"]  # fmt: skip


async def test_an_open_trade_holds_the_count(pg_pool):
    """A slow winner still open is not skipped for the quick losses after it."""
    pool = pg_pool
    await trade(pool, 1, T0, [100, 100.5])
    await trade(pool, 2, T0 + timedelta(minutes=30), [98])
    rows = await E._trades(pool, W, since=T0 - timedelta(days=1))
    # both walk the same candles: the first is stopped by the second's fall, so end them apart
    later = T0 + timedelta(minutes=10)
    new = {**R.BASE, "trail": 1.5}
    assert await E.diffs(pool, rows, R.BASE, new, {}, later) == []
    assert len(await E.diffs(pool, rows, R.BASE, new, {}, T0 + timedelta(days=1))) == 2


async def test_owner_undo_off_and_jarvis(pg_pool, bus):
    pool = pg_pool
    c = T.Ctx(pool, bus, None)
    _, said, _ = await T.run_tool(c, "self_improvement", {})
    assert "OFF" in said
    _, said, _ = await T.run_tool(c, "propose", {"kind": "self_improve", "why": "20 paper trades"})
    assert "waiting for the owner" in said and not await E.enabled(pool)
    await E.switch(pool, True, "user:o")
    wide = {**R.BASE, "trail": 1.5}

    async def kept(status):
        await E._set(pool, W, wide)
        return await pool.fetchval(
            "INSERT INTO evolve_trials (strategy, kind, before, after, status, kept_at) VALUES"
            " ($1, 'trail+', $2::jsonb, $3::jsonb, $4, now()) RETURNING id",
            W, json.dumps(R.BASE), json.dumps(wide), status,
        )  # fmt: skip

    ok, said = await E.undo(pool, await kept("good"))
    assert ok and await E.exits_of(pool, W) == R.BASE, said
    assert not (await E.undo(pool, 1))[0]
    await kept("watching")
    b = await E.board(pool)
    assert b["on"] and b["bots"][0]["exits"] == ["trailing stop further behind (1.5x)"]
    # Jarvis may only switch it off; a change still watched goes back; the undo is one tap
    _, said, ok = await T.run_tool(c, "pause_self_improvement", {"reason": "paper losing"})
    assert ok and not await E.enabled(pool) and await E.exits_of(pool, W) == R.BASE
    cid = await pool.fetchval("SELECT id FROM jarvis_changes ORDER BY id DESC LIMIT 1")
    assert (await changes.undo(pool, cid, "user:o"))[0] and await E.enabled(pool)
    # something outside the fence in the table is never used
    await pool.execute("UPDATE evolve_bots SET exits = '{\"stop\": 9}'")
    assert await E.exits_of(pool, W) == R.BASE


async def test_paper_trade_uses_it_and_leaves_with_the_trend(pg_pool, bus, monkeypatch):
    pool = pg_pool
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    await E.switch(pool, True, "user:o")
    await E._set(pool, W, {**R.BASE, "stop": 0.75, "flip": 1.0})
    a = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", bot=Bot(pool, bus))
    await a._paper_wide("BTCUSD", IDEA)
    t = await pool.fetchrow("SELECT * FROM bot_trades")
    assert t["mode"] == "paper" and float(t["stop_loss"]) == 49_400  # 600 away, was 800
    assert 0 < float(t["risk_usd"]) <= 5  # a nearer stop never means more dollars at risk
    t0 = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=30)
    await pool.execute("UPDATE bot_trades SET filled_at = $1, opened_at = $1", t0)
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source)"
        " VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 1, false, 'delta')",
        [(t0 + timedelta(minutes=k), p) for k, p in ((1, 50_100), (2, 50_200), (3, 49_900))],
    )

    async def turn(pool, symbol, side, since):
        return int((t0 + timedelta(minutes=3)).timestamp())

    monkeypatch.setattr(E, "turned_now", turn)
    # switched off meanwhile: the open trade still ends by the exits it was opened with
    await E.switch(pool, False, "user:o")
    await a.bot.manage()
    t = await pool.fetchrow("SELECT * FROM bot_trades")
    assert float(t["exit_price"]) == 50_200 and t["note"] == "the 4h trend turned"
    await a._paper_wide("BTCUSD", IDEA | {"time": 2})
    new = await pool.fetchrow("SELECT * FROM bot_trades WHERE closed_at IS NULL")
    assert float(new["stop_loss"]) == 49_200  # its own exits again
    assert await pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_the_4h_trend_from_candles(pg_pool):
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    # up for 70 bars of 4h, then down hard
    prices = [100 + i for i in range(70)] + [168 - 8 * i for i in range(10)]
    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source)"
        " VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 1, false, 'delta')",
        [(t0 + timedelta(hours=4 * i), p) for i, p in enumerate(prices)],
    )
    path = await E.trends(pg_pool, "BTCUSD", t0 + E.WARM, t0 + timedelta(days=20))
    assert path[60][1] == 1 and path[10][1] == 0 and path[-1][1] == -1
    at = E.turned(path, "buy", (t0 + timedelta(hours=4 * 65)).timestamp())
    assert at is not None and at > (t0 + timedelta(hours=4 * 70)).timestamp()
