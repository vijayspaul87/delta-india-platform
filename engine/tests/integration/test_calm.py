"""The calm-month bot on a database: it takes every STRONG idea of a calm month, one open per
symbol, beside the STRONG alerts, and the chart gets both with entry and exit."""

from datetime import UTC, datetime, timedelta

import pytest

from engine.agents.reviewer import ReviewerAgent
from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot
from engine.analysis import calm, strongsignals
from engine.analysis import conviction as C
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.tests.integration.test_conviction import rep

CALM = "conviction_calm"
UP = {"daily": 1, "4h": 1, "1h": 1, "15m": 1}


async def hours(pool, sym="BTCUSD", *, last=0.5, days=200):
    """Hourly candles up to now that swing by 2, and by `last` in the last 28 days."""
    top = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ($1, '1h', $2, $3, $3, $3, $3, 1, false, 't')",
        [(sym, top - timedelta(hours=k), 100 + (last if k <= calm.WIN else 2) * (-1) ** k)
         for k in range(1, days * 24)],
    )  # fmt: skip


@pytest.fixture
async def agent(pg_pool, bus):
    await pg_pool.execute("DELETE FROM market_calls")
    await pg_pool.execute(
        "INSERT INTO strategies (name, state) VALUES ('conviction_calm', 'paper'),"
        " ('conviction_4h', 'paper') ON CONFLICT (name) DO UPDATE SET state = 'paper',"
        " paused = false"
    )
    await pg_pool.execute("UPDATE bot_config SET risk_usd = 50")
    return SetupsAgent(pg_pool, bus, [], "http://api/x", bot=Bot(pg_pool, bus))


async def sent(bus):
    return [(k, d) for _, k, d in await bus.read(ALERTS) if k in (C.SOURCE, C.CALM_KIND)]


async def test_a_calm_month_idea_is_alerted_and_traded(pg_pool, bus, agent):
    await hours(pg_pool)
    await C.run(pg_pool, bus, {"BTCUSD": rep("BTCUSD", UP)}, ALERTS)
    ((kind, d),) = await sent(bus)  # one alert, not one per strategy
    assert kind == C.SOURCE and d["calm"] is True and "💎 calm month" in d["title"]
    assert d["exit_plan"].startswith("no target") and d["trail_from"] > d["entry"]
    assert await agent.calm_paper() == 1 and await agent.conviction_paper() == 1
    assert await agent.calm_paper() == 0  # once
    b = await strongsignals.board(pg_pool, "BTCUSD")
    (s,) = b["signals"]  # the same moment: one mark, the calm one
    assert (s["kind"], s["call"], s["status"], b["now"]) == ("calm", "BUY", "open", "BUY")
    assert s["stop"] == s["stop0"] == d["stop"] and b["month"]["calm"] is True
    # a calm trade from earlier in the same 4h candle does not hide a STRONG that runs
    await pg_pool.execute(
        "UPDATE bot_trades SET filled_at = filled_at - interval '20 min', closed_at = now()"
        " WHERE strategy = $1", CALM,
    )  # fmt: skip
    b = await strongsignals.board(pg_pool, "BTCUSD")
    assert [(s["kind"], s["status"]) for s in b["signals"]] == [("calm", "closed"),
                                                                ("strong", "open")]  # fmt: skip
    assert b["now"] == "BUY" and b["running"]["kind"] == "strong"


async def test_its_own_alert_while_a_strong_runs(pg_pool, bus, agent):
    """The STRONG record stays one at a time; the calm bot, being free, still gets its idea."""
    await hours(pg_pool)
    r = {"BTCUSD": rep("BTCUSD", UP)}
    await C.run(pg_pool, bus, r, ALERTS)
    await pg_pool.execute("DELETE FROM exit_ideas")  # as if a new 4h candle
    await C.run(pg_pool, bus, r, ALERTS)
    assert [k for k, _ in await sent(bus)] == [C.SOURCE, C.CALM_KIND]
    assert await pg_pool.fetchval("SELECT count(*) FROM market_calls") == 1
    await C.run(pg_pool, bus, r, ALERTS)  # the same candle: said once
    assert await agent.calm_paper() == 1
    await pg_pool.execute("DELETE FROM exit_ideas")
    await C.run(pg_pool, bus, r, ALERTS)  # it holds a trade now
    await pg_pool.execute("DELETE FROM exit_ideas")
    await pg_pool.execute("UPDATE bot_trades SET closed_at = now()")
    await pg_pool.execute("UPDATE strategies SET paused = true WHERE name = $1", CALM)
    await C.run(pg_pool, bus, r, ALERTS)  # switched off
    assert len(await sent(bus)) == 2


@pytest.mark.parametrize("history", ["wild", "none", "old"])
async def test_no_trade_when_the_month_is_wild_or_not_known(pg_pool, bus, agent, history):
    if history != "none":
        await hours(pg_pool, last=4 if history == "wild" else 0.5)
    if history == "old":
        await pg_pool.execute("DELETE FROM candles WHERE ts > now() - interval '1 day'")
    await C.run(pg_pool, bus, {"BTCUSD": rep("BTCUSD", UP)}, ALERTS)
    ((kind, d),) = await sent(bus)
    assert kind == C.SOURCE and "calm" not in d["title"]
    assert d["calm"] is (False if history == "wild" else None)
    assert await agent.calm_paper() == 0


async def test_held_and_finished_signals(pg_pool, bus, agent):
    async def hold(c, market):
        return "hold", "too stretched"

    await C.run(pg_pool, bus, {"XAUTUSD": rep("XAUTUSD", UP)}, ALERTS, reviewer=hold)
    b = await strongsignals.board(pg_pool, "XAUTUSD")
    assert b["now"] == "WAIT" and b["running"] is None
    assert b["signals"][0]["call"] == "WAIT" and b["signals"][0]["why"] == "too stretched"
    await C.run(pg_pool, bus, {"BTCUSD": rep("BTCUSD", UP)}, ALERTS)
    await agent.conviction_paper()
    await pg_pool.execute(
        "UPDATE bot_trades SET closed_at = now(), exit_price = 103, result = 'trail', r_mult = 1.9"
    )
    b = await strongsignals.board(pg_pool, "BTCUSD")
    (s,) = b["signals"]
    assert (s["status"], s["exit"], s["r"], b["now"]) == ("closed", 103.0, 1.9, "WAIT")
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    _, text, ok = await T.run_tool(c, "strong_signals", {})
    assert ok and "exit 103.0 (+1.90R)" in text and "held back (too stretched)" in text
    assert "not known yet" in text


async def test_history_is_loaded_once_a_day_and_retried(pg_pool, bus, monkeypatch):
    got = []

    async def fill(settings, pool, symbols, now):
        got.append(symbols)
        return 0 if len(got) == 1 else 9000

    monkeypatch.setattr(calm, "fill", fill)
    a = ReviewerAgent(Settings(ai_checkin_symbols="BTCUSD"), pg_pool, bus, client=None)
    now, flag = datetime.now(UTC), f"{bus.prefix}reviewer:calm-history"
    assert await a.maybe_history(now) == 0
    assert 0 < await bus.redis.ttl(flag) <= 3600  # nothing came: again in an hour
    await bus.redis.delete(flag)
    assert await a.maybe_history(now) == 9000 and await a.maybe_history(now) == 0
    assert await bus.redis.ttl(flag) > 80_000 and got == [["BTCUSD"], ["BTCUSD"]]
