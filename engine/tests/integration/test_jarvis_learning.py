"""Jarvis phase 2 on a real database: a pattern with a check is tested on later trades and
becomes a rule (or is retired); rules lead every thought; the morning plan / evening report run
once a day with the learning check and are posted to Mattermost; remember skips duplicates; the
news and my_day tools."""

from datetime import UTC, datetime, timedelta

from engine.agents.jarvis import JarvisAgent
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E
from engine.jarvis import learn
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import FakeClaude, text


def settings(**kw):
    return Settings(anthropic_api_key="test-key", **kw)


async def trade(pool, r: float, *, symbol="BTCUSD", side="sell", setup="pullback", hour=7,
                strategy="autopilot", days_ago=0):  # fmt: skip
    opened = (datetime.now(UTC) - timedelta(days=days_ago)).replace(hour=hour, minute=5)
    await pool.execute(
        "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit, risk_usd,"
        " setup_id, opened_at, closed_at, result, r_mult, strategy, context) VALUES ('paper', $1,"
        " $2, 1, 100, 99, 102, 10, 's', $3::timestamptz, $3::timestamptz + interval '1 hour',"
        " 'closed', $4, $5,"
        " jsonb_build_object('setup', $6::text))",
        symbol, side, opened, r, strategy, setup,
    )  # fmt: skip


async def pattern(pool, spec, created=None):
    return await pool.fetchval(
        "INSERT INTO jarvis_memory (kind, symbol, text, check_spec, created_at) VALUES"
        " ('pattern', 'BTCUSD', $1, $2::jsonb, $3) RETURNING id",
        learn.describe(spec), __import__("json").dumps(spec),
        created or datetime.now(UTC) - timedelta(days=30),
    )  # fmt: skip


async def test_patterns_become_rules_or_retire_on_evidence(pg_pool):
    loses = {"expect": "loses", "symbol": "BTCUSD", "side": "sell", "hour_from": 6, "hour_to": 9}
    wins = {"expect": "wins", "symbol": "BTCUSD", "setup": "breakout"}
    p1, p2 = await pattern(pg_pool, loses), await pattern(pg_pool, wins)
    for i in range(20):
        await trade(pg_pool, -1.0 if i < 18 else 1.5, days_ago=i % 10)  # 18 of 20 lost
    for _ in range(10):
        await trade(pg_pool, -1.0, setup="breakout", side="buy", hour=14)  # breakouts lose
    await trade(pg_pool, -1.0, hour=15)  # sell, outside 06-09: not counted
    await trade(pg_pool, -1.0, symbol="XAUTUSD")  # other symbol: not counted
    await trade(pg_pool, -1.0, days_ago=40)  # before the pattern was saved: not counted

    assert await learn.evaluate(
        pg_pool, learn.clean(loses), datetime.now(UTC) - timedelta(days=30)
    ) == (20, 18)
    changes = {c.id: c for c in await learn.update_all(pg_pool)}
    assert changes[p1].became == "rule" and changes[p2].became == "retired"
    assert "became a RULE" in changes[p1].line() and "18 of 20" in changes[p1].line()
    r1 = await pg_pool.fetchrow("SELECT * FROM jarvis_memory WHERE id = $1", p1)
    assert r1["kind"] == "rule" and r1["samples"] == 20 and r1["promoted_at"] is not None
    r2 = await pg_pool.fetchrow("SELECT * FROM jarvis_memory WHERE id = $1", p2)
    assert r2["retired"] and r2["retired_at"] is not None
    assert await learn.update_all(pg_pool) == []  # nothing new: no changes reported

    core = await learn.core_text(pg_pool)
    assert core.startswith("What you know") and f"#{p1} rule BTCUSD" in core
    assert "18 of 20 trades agreed" in core and f"#{p2} " not in core


async def test_rules_lead_the_first_message_of_a_thought(pg_pool, bus):
    await pg_pool.execute(
        "INSERT INTO jarvis_memory (kind, text, confidence)"
        " VALUES ('rule', 'Skip Friday gold', 0.8)"
    )
    fake = FakeClaude([[text("**What happened:** ok")]])
    tid = await E.create_task(
        pg_pool,
        origin="owner",
        trigger_kind="ask",
        title="q",
        prompt="<question>hi</question>",
        model="claude-opus-5-5",
    )
    await E.Thinker(settings(), pg_pool, bus, fake).work(tid)
    first = fake.calls[0]["messages"][0]["content"][0]["text"]
    assert first.startswith("What you know") and "Skip Friday gold" in first
    assert first.rstrip().endswith("<question>hi</question>")


async def test_plan_and_report_once_a_day_then_posted(pg_pool, bus):
    spec = {"expect": "loses", "symbol": "BTCUSD", "side": "sell"}
    await pattern(pg_pool, spec)
    await trade(pg_pool, -1.0)
    fake = FakeClaude([[text("**What happened:** quiet night.\n**Build next:** 1. a")]])
    agent = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    early = datetime.now(UTC).replace(hour=2, minute=0)
    assert await agent.schedules(early) is None  # before 03:00 UTC: nothing
    at = early.replace(hour=3, minute=1)
    tid = await agent.schedules(at)
    assert tid is not None and await agent.schedules(at) is None  # once a day
    # too late (a deploy at 07:00 UTC): no plan that day
    other = JarvisAgent(settings(jarvis_report_utc=""), pg_pool, bus, client=fake)
    assert await other.schedules(at.replace(hour=7) + timedelta(days=1)) is None
    t = await pg_pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
    assert t["origin"] == "schedule" and t["trigger_kind"] == "plan"
    assert t["model"] == "claude-opus-5-5" and "Learning check tonight:" in t["prompt"]
    assert "1 of 1 trades agreed" in t["prompt"]
    learned = await pg_pool.fetch("SELECT * FROM jarvis_steps WHERE kind = 'learn'")
    assert len(learned) == 1

    await bus.ensure_group(ALERTS, "test")
    assert await E.Thinker(settings(), pg_pool, bus, fake).work(tid) == "done"
    assert await agent.post(tid)
    msgs = await bus.read_group("test", "t", [ALERTS], count=10, block_ms=10)
    ans = [d for _, _, k, d in msgs if k == "jarvis.answer"]
    assert ans and ans[0]["title"].startswith("JARVIS · Morning plan")
    assert ans[0]["severity"] == "important" and "quiet night" in ans[0]["note"]

    # an event thought that did nothing is not posted; a Mattermost question is
    quiet = await E.create_task(pg_pool, origin="event", trigger_kind="x", title="t", prompt="p",
                                model="m")  # fmt: skip
    await pg_pool.execute("UPDATE jarvis_tasks SET status='done', answer='a' WHERE id=$1", quiet)
    assert not await agent.post(quiet)
    mm = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="You asked: gold?",
                             prompt="p", model="m", by="mattermost:vijay")  # fmt: skip
    await pg_pool.execute("UPDATE jarvis_tasks SET status='done', answer='a' WHERE id=$1", mm)
    assert await agent.post(mm)


async def test_report_is_skipped_over_budget(pg_pool, bus):
    agent = JarvisAgent(settings(jarvis_daily_usd=0.0), pg_pool, bus, client=FakeClaude([]))
    assert await agent.schedules(datetime.now(UTC).replace(hour=18, minute=30)) is None
    skip = await pg_pool.fetchval("SELECT title FROM jarvis_steps WHERE kind = 'skip'")
    assert "budget" in skip


async def test_remember_with_check_news_and_my_day(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    _, out, ok = await T.run_tool(c, "remember", {
        "kind": "pattern", "symbol": "BTCUSD", "text": "Asia-hour BTC sells lose",
        "check": {"expect": "loses", "side": "sell", "hour_from": 0, "hour_to": 3}})  # fmt: skip
    assert ok and "Checked every night" in out
    row = await pg_pool.fetchrow("SELECT check_spec FROM jarvis_memory")
    assert '"symbol": "BTCUSD"' in row["check_spec"]
    _, again, _ = await T.run_tool(
        c, "remember", {"kind": "note", "text": "asia-hour btc sells lose"}
    )
    assert again.startswith("Already remembered")

    now = datetime.now(UTC)
    await pg_pool.execute(
        "INSERT INTO news_items (id, source, topic, title, link, published_at, score, level)"
        " VALUES ('n1', 'Reuters', 'forex', 'ECB cuts rates', 'http://x', $1, 9, 'major')",
        now - timedelta(hours=1),
    )
    await pg_pool.execute(
        "INSERT INTO econ_events (id, title, country, at, impact, forecast, previous)"
        " VALUES ('e1', 'US CPI', 'US', $1, 'High', '3.1%', '3.0%')",
        now + timedelta(hours=3),
    )
    _, news, ok = await T.run_tool(c, "news", {})
    assert ok and "ECB cuts rates" in news and "US CPI" in news and "forecast 3.1%" in news
    await E.create_task(pg_pool, origin="event", trigger_kind="x", title="Gold dip", prompt="p",
                        model="m")  # fmt: skip
    _, day, ok = await T.run_tool(c, "my_day", {})
    assert ok and "Gold dip" in day and "Asia-hour BTC sells lose" in day
