"""The exit scoreboard on a database: every idea counted once, read on in steps with the same result
as in one go, running ones at the price now, and never a trade or a setting."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot
from engine.analysis import evolve as E
from engine.analysis import evolve_rules as R
from engine.analysis import scoreboard as S
from engine.jarvis import tools as T
from engine.scripts import learncheck
from engine.strategies.registry import WIDE_STRATEGY as W

MIGRATIONS = Path(__file__).parents[2] / "db" / "migrations"
OWN = {"stop0": "99", "atr": "1", "mult": 1.0, "after_r": 1.0, "be_r": 0}
RIDE = [100, 101.5, 102.5, 101.3, 104, 106, 104, 98]  # a trail of 1.5 rides the first dip
BASE, WIDER = E.key(R.BASE), E.key({**R.BASE, "trail": 1.5})


async def candles(pool, t0, prices, minutes=1):
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 1, false, 'delta')",
        [(t0 + timedelta(minutes=minutes * (k + 1)), p) for k, p in enumerate(prices)],
    )


async def idea(pool, key, at):
    await S.add(pool, W, "BTCUSD", key, "buy", 100.0, OWN)
    await pool.execute("UPDATE exit_ideas SET at = $2 WHERE key = $1", key, at)


async def runs(pool, key):
    r = await pool.fetchrow("SELECT * FROM exit_ideas WHERE key = $1", key)
    return json.loads(r["runs"]), r["done"]


async def test_read_on_in_steps(pg_pool):
    pool = pg_pool
    now = datetime.now(UTC)
    t0 = datetime.fromtimestamp(now.timestamp() // E.FOUR_H * E.FOUR_H, UTC) - timedelta(days=3)
    await candles(pool, t0, RIDE, minutes=180)
    await idea(pool, "steps", t0)
    await S.add(pool, W, "BTCUSD", "steps", "buy", 100.0, OWN)  # the same candle again
    assert await pool.fetchval("SELECT count(*) FROM exit_ideas") == 1
    assert await S.refresh(pool, t0 + timedelta(hours=8, minutes=20)) == 1
    r, done = await runs(pool, "steps")
    assert not done and r[BASE][3] is None and 1 < r[BASE][4] < 1.5  # running: at the price then
    assert await S.refresh(pool, t0 + timedelta(hours=8, minutes=40)) == 0  # once a 4h candle
    for h in (12, 16, 20, 24, 28):
        await S.refresh(pool, t0 + timedelta(hours=h, minutes=20))
    r, done = await runs(pool, "steps")
    assert done and len(r) == 13 and r[WIDER][4] > r[BASE][4]
    # in one go: the same; and the same as the engine's own replay of a trade
    await idea(pool, "once", t0)
    await S.refresh(pool, t0 + timedelta(hours=28, minutes=20))
    assert (await runs(pool, "once"))[0] == r
    assert await S.refresh(pool, now) == 0  # finished ones are not read again
    # exits the bot earned later are added to finished ideas too
    await E.switch(pool, True, "user:o")
    two = {**R.BASE, "trail": 1.5, "be": 1.0}
    await E._set(pool, W, two)
    assert await S.refresh(pool, now) == 2
    b = (await S.board(pool))["bots"][0]
    assert b["ideas"] == 2 and b["running"] == 0 and len(b["versions"]) == 14
    assert [v["key"] for v in b["versions"] if v["in_use"]] == [E.key(two)]
    assert b["versions"][0]["avg_r"] >= b["versions"][-1]["avg_r"]
    assert {v["verdict"] for v in b["versions"]} == {"own", "early"}


async def test_no_prices_yet_waits(pg_pool):
    t0 = datetime.now(UTC) - timedelta(days=1)
    await idea(pg_pool, "none", t0)
    await S.refresh(pg_pool)
    b = await S.board(pg_pool)
    assert b["waiting"] == 1 and b["bots"][0]["ideas"] == 0
    await candles(pg_pool, t0, RIDE)
    await pg_pool.execute("UPDATE exit_ideas SET upto = $1", t0 + timedelta(hours=2))
    await S.refresh(pg_pool)
    assert (await S.board(pg_pool))["bots"][0]["ideas"] == 1


async def test_an_old_idea_without_prices_is_left_alone(pg_pool):
    await idea(pg_pool, "none", datetime.now(UTC) - timedelta(days=E.HOLD_DAYS + 5))
    assert await S.refresh(pg_pool) == 1 and await S.refresh(pg_pool) == 0


async def test_server_learn_fills_and_reports(pg_pool):
    t0 = datetime.now(UTC) - timedelta(days=2)
    for i in range(S.PER_PASS + 5):  # more than one pass
        await idea(pg_pool, f"i{i}", t0)
    await candles(pg_pool, t0, RIDE)
    before = await pg_pool.fetch("SELECT * FROM strategies ORDER BY name")
    assert (await learncheck.fill(pg_pool))[0] == S.PER_PASS + 5
    assert (await learncheck.fill(pg_pool))[0] == 0
    said = await learncheck.report(pg_pool)
    assert "LOOK BTCUSD prices: last one 48 h ago" in said  # stale prices are called out
    assert "OK   exit scoreboard: 25 of 25 ideas have prices" in said
    assert "25 ideas (0 still running)" in said and "Self-improvement is OFF" in said
    assert before == await pg_pool.fetch("SELECT * FROM strategies ORDER BY name")
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_every_idea_counts_and_nothing_is_placed(pg_pool, bus):
    pool = pg_pool
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    a = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", bot=Bot(pool, bus))
    s = {"side": "buy", "entry": 50_000, "stop": 49_800, "target_2r": 50_400}
    for t in (1, 2, 2):
        await a._paper_wide("BTCUSD", s | {"time": t})
    assert await pool.fetchval("SELECT count(*) FROM exit_ideas") == 2
    assert await pool.fetchval("SELECT count(*) FROM bot_trades") == 1  # one open at a time
    # 1R in dollars: 200 points x 0.001 x 1000 lots, a quarter of the size on a 4x stop
    await pool.execute(
        "UPDATE exit_ideas SET runs = jsonb_build_object($1::text, '[0,0,0,1,0.5]'::jsonb)", BASE
    )
    v = (await S.board(pool))["bots"][0]["versions"][0]
    assert v["usd"] == 100 and v["avg_r"] == 0.5
    _, said, _ = await T.run_tool(T.Ctx(pool, bus, None), "exit_scoreboard", {})
    assert "2 ideas" in said and "its own exits: +0.50R" in said
    assert await pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_filled_from_the_ideas_already_sent(pg_pool):
    pool = pg_pool
    await pool.execute(
        "INSERT INTO alert_log (severity, kind, title, body, channels, payload) SELECT 'info',"
        " 'signal.confluence', 't', 'b', '{}', p::jsonb FROM unnest($1::text[]) p",
        [
            json.dumps({"id": "ob:BTCUSD:77", "symbol": "BTCUSD", "side": "sell", "entry": 100,
                        "stop": 101}),
            json.dumps({"id": "ob:BTCUSD:78", "symbol": "BTCUSD", "side": "buy", "entry": 100,
                        "merged": "x"}),  # no stop kept: cannot be replayed
        ],
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, agree, against,"
        " frames, confidence, entry, stop, target, exits) VALUES ('signal.strong', 'a',"
        " 'BTCUSD', 'BUY', 'buy', 0, 0, 0, 'high', 100, 99, 1000, $1::jsonb)",
        json.dumps(OWN),
    )
    await pool.execute((MIGRATIONS / "0085_exit_scoreboard.sql").read_text())
    got = {r["strategy"]: r for r in await pool.fetch("SELECT * FROM exit_ideas")}
    assert len(got) == 2 and got[W]["key"] == "77:sell"
    assert json.loads(got[W]["exits"])["stop0"] == "104"
    assert json.loads(got["conviction_4h"]["exits"]) == OWN
