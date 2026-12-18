"""The chart watch and the setup review on a real database with a fake Claude: a fast gold move
and a touch of a strong key level wake Jarvis once each (not again within the quiet time); a
regime zone change is seen on the hourly check; a bot trade that opens gets a second opinion,
and the verdict is posted for Mattermost; JARVIS_SETUP_REVIEW=false turns that off."""

from datetime import UTC, datetime, timedelta

from engine.agents.jarvis import JarvisAgent
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E
from engine.tests.integration.test_jarvis_agent import FakeClaude, settings, text
from engine.tests.integration.test_jarvis_desk import candles


async def minutes(pool, sym, prices):
    t0 = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=len(prices))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ($1, '1m', $2, $3, $3, $3, $3, 1, 'test') ON CONFLICT DO NOTHING",
        [(sym, t0 + timedelta(minutes=i), p) for i, p in enumerate(prices)],
    )


async def strong_level(pool, sym, price, half):
    await pool.execute(
        "INSERT INTO key_levels (symbol, price, lo, hi, touches, tests, held, broke, hold_rate,"
        " strong, first_ts, last_ts) VALUES ($1, $2, $3, $4, 3, 3, 3, 0, 1, true, 0, 0)",
        sym, price, price - half, price + half,
    )  # fmt: skip


async def tasks(pool):
    return await pool.fetch("SELECT * FROM jarvis_tasks ORDER BY id")


async def test_the_watch_wakes_jarvis_on_a_move_and_a_level_once(pg_pool, bus):
    await minutes(pg_pool, "XAUTUSD", [4000 + i * 2 for i in range(15)])  # +0.7% in 15 min
    await strong_level(pg_pool, "XAUTUSD", 4030, 5)  # last price 4028: inside the zone
    agent = JarvisAgent(settings(), pg_pool, bus, client=FakeClaude([]))
    agent.watch._last_regime = 1e18  # no regime check in this test
    ids = await agent.watch_charts(now=1000)
    rows = await tasks(pg_pool)
    assert len(ids) == 2 and {r["trigger_kind"] for r in rows} == {
        "chart_move_XAUTUSD", "chart_level_XAUTUSD"}  # fmt: skip
    assert any("Gold +0.70% in 15 min" in r["title"] for r in rows)
    assert any("strong level 4,030.00 (from below)" in r["title"] for r in rows)
    assert await agent.watch_charts(now=1030) == []  # once a minute at most
    assert await agent.watch_charts(now=1100) == []  # the same move / level: quiet


async def test_a_regime_change_is_seen_on_the_hourly_check(pg_pool, bus):
    await candles(pg_pool, "BTCUSD", 260)  # a steady climb: not UNKNOWN
    agent = JarvisAgent(settings(), pg_pool, bus, client=FakeClaude([]))
    await bus.redis.set(f"{bus.prefix}jarvis:watch:zone:BTCUSD", "RISK_OFF")
    await agent.watch_charts(now=5000)
    (t,) = await tasks(pg_pool)
    assert t["trigger_kind"] == "chart_regime_BTCUSD" and "regime RISK_OFF ->" in t["title"]
    assert await agent.watch_charts(now=5100) == []  # checked hourly; zone stored now


async def test_a_trade_that_opens_gets_a_second_opinion_posted(pg_pool, bus):
    fake = FakeClaude([[text("**Verdict:** CAUTION: against the 4h trend")]])
    agent = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    await bus.ensure_group(ALERTS, "test")
    opened = {"title": "PAPER LONG 1 BTCUSD @ 50000 · Autopilot", "symbol": "BTCUSD",
              "mode": "paper", "strategy": "autopilot", "stop_loss": "49500"}  # fmt: skip
    tid = await agent.on_event("bot.open", opened)
    assert tid is not None
    await agent.thinker.work(tid)
    assert await agent.post(tid)
    msgs = await bus.read_group("test", "t", [ALERTS], count=10, block_ms=10)
    answer = [d for _, _, k, d in msgs if k == "jarvis.answer"]
    assert answer and "CAUTION" in answer[0]["note"] and "Setup:" in answer[0]["title"]
    off = JarvisAgent(settings(jarvis_setup_review=False), pg_pool, bus, client=fake)
    assert await off.on_event("bot.open", {"title": "x", "symbol": "XAUTUSD"}) is None
    assert await E.spent_today(pg_pool) > 0
