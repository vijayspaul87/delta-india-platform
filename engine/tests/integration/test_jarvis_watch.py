"""The chart watch and the setup review on a real database with a fake Claude: a fast gold move
and a touch of a strong key level wake Jarvis once each (not again within the quiet time); a
regime zone change is seen on the hourly check; a bot trade that opens gets a second opinion,
and the verdict is posted for Mattermost; JARVIS_SETUP_REVIEW=false turns that off."""

from datetime import UTC, datetime, timedelta

from engine.agents.jarvis import JarvisAgent
from engine.common.mmformat import alert_message
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E
from engine.jarvis import triggers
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


async def test_the_owners_own_positions_are_checked_and_watched(pg_pool, bus):
    """A position opened by hand gets a check (deep model) whose answer is posted and fed to
    the app's spoken heads-up; without a stop, a heads-up after the grace time, once; a bot's
    position is left to the bot; JARVIS_POSITIONS=false turns it off."""
    from engine.jarvis import watch

    fake = FakeClaude([[text("No stop on this long. Put one under 49,400.")]])
    agent = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    agent.watch._last_regime = 1e18
    await minutes(pg_pool, "BTCUSD", [50_000.0] * 5)
    await pg_pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 10, 50000, '{}')"
    )
    tid = await agent.on_event("position.opened", {"title": "Position opened: BTCUSD long 10",
                                                   "symbol": "BTCUSD", "size": "10"})  # fmt: skip
    t = await pg_pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
    assert t["trigger_kind"] == "position_BTCUSD" and t["model"] == settings().jarvis_deep_model
    await bus.ensure_group(ALERTS, "test")
    await agent.thinker.work(tid)
    assert await agent.post(tid)
    msgs = await bus.read_group("test", "t", [ALERTS], count=10, block_ms=10)
    ans = [d for _, _, k, d in msgs if k == "jarvis.answer"]
    assert ans and ans[0]["severity"] == "important" and "49,400" in ans[0]["note"]

    [p] = await watch.owner_positions(pg_pool)
    assert p["stop"] is None and p["price"] == 50_000 and p["long"]
    assert await agent.watch.positions(now=10_000) == []  # just seen: grace for a stop
    [ev] = await agent.watch.positions(now=10_000 + watch.POS_NOSTOP_GRACE_S)
    assert ev.kind == "position.nostop" and ev.data["title"] == "Your Bitcoin long has NO stop-loss"
    assert await agent.watch.positions(now=10_500) == []  # once an hour

    # a stop and a take-profit order now; the price falls close to the stop
    await pg_pool.execute(
        "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, size,"
        " stop_price, state, raw) VALUES (1, 'manual', 'BTCUSD', 'sell', 'market_order',"
        " 'stop_loss_order', 10, 49600, 'open', '{}'), (2, 'manual', 'BTCUSD', 'sell',"
        " 'market_order', 'take_profit_order', 10, 51000, 'open', '{}')"
    )
    await minutes(pg_pool, "BTCUSD", [49_650.0])
    await pg_pool.execute(
        "UPDATE candles SET close = 49650 WHERE symbol = 'BTCUSD'"
        " AND ts = (SELECT max(ts) FROM candles WHERE symbol = 'BTCUSD')"
    )
    [ev] = await agent.watch.positions(now=11_000)
    assert ev.kind == "position.near_stop" and ev.data["stop"] == 49_600.0
    assert ev.data["target"] == 51_000.0

    # a bot holding the symbol: not the owner's
    await pg_pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id) VALUES ('live', 'autopilot', 'BTCUSD', 'buy', 10,"
        " 50000, 49600, 51000, 4, 'a1')"
    )
    assert await watch.owner_positions(pg_pool) == []
    assert await agent.on_event("position.opened", {"title": "x", "symbol": "BTCUSD"}) is None
    off = JarvisAgent(settings(jarvis_positions=False), pg_pool, bus, client=fake)
    assert await off.on_event("position.opened", {"title": "x", "symbol": "XAUTUSD"}) is None


async def test_a_fast_bitcoin_move_gets_jarvis_view_like_gold(pg_pool, bus):
    """It was thought about but never posted, so the owner heard about gold only (2027-01-01)."""
    fake = FakeClaude([[text("**Read:** a flush into 48,900, the 4h trend is still up")]])
    agent = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    await bus.ensure_group(ALERTS, "test")
    move = {"title": "BTC down -1.20% in 15 min (now 49,000)", "symbol": "BTCUSD",
            "change_pct": -1.2, "price": "49000", "severity": "important"}  # fmt: skip
    assert triggers.comments_on("btc.move", move)
    tid = await agent.on_event("btc.move", move, "77-0")
    t = await pg_pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
    assert t["trigger_kind"] == "chart_move_BTCUSD" and "take_trade" not in t["prompt"]
    await agent.thinker.work(tid)
    assert await agent.post(tid)
    msgs = await bus.read_group("test", "t", [ALERTS], count=10, block_ms=10)
    [ans] = [d for _, _, k, d in msgs if k == "jarvis.answer"]
    assert "4h trend is still up" in ans["note"]
    assert ans["for_alert"] == "77-0"  # inside the BTC message, not a second one
    assert str(alert_message("important", "btc.move", move["title"], "",
                             move | {"jarvis": ans["note"]})).count("still up") == 1  # fmt: skip
    # major news stays as it was: its own message, no view added
    assert not triggers.comments_on("news.major", {"title": "x", "critical": True})
