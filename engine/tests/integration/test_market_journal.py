"""The market journal on a real database: every 10 minutes per symbol the analyst answers the
same questions and makes one call; the call is graded from the candles when its window ends;
the scorecard and the last calls go into the next check-in, the digest and /ask; a change of
view is posted; a closed gold market is skipped; levels on the wrong side are marked."""

from datetime import UTC, datetime, timedelta

from engine.agents.reviewer import ReviewerAgent
from engine.analysis import ai
from engine.analysis import marketjournal as mj
from engine.analysis import tradereview as tr
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.tests.integration.test_reviewer_agent import FakeClaude, settings

# last week's Wednesday (gold open): the scorecards look back from today, so a fixed date goes stale
_day = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
NOW = _day - timedelta(days=(_day.weekday() - 2) % 7 + (7 if _day.weekday() in (2, 3) else 0))
ANSWERS = {k: f"answer to {k}" for k, _ in mj.QUESTIONS}


def call(bias="up", target=50_300.0, invalid=49_900.0, conf="medium", horizon="60"):
    return {"headline": f"Buyers in control above the POC; {bias}", "answers": ANSWERS,
            "bias": bias, "confidence": conf, "target": target, "invalid": invalid,
            "horizon_min": horizon, "watch": "a close back under 50,000"}  # fmt: skip


async def candles(pool, start, n, px=50_000.0, step=0.0, sym="BTCUSD"):
    rows = []
    for i in range(n):
        p = px + step * i
        rows.append((sym, start + timedelta(minutes=i), p, p + 20, p - 20, p + step / 2))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'1m',false,$2,$3,$4,$5,$6,'t') ON CONFLICT DO NOTHING",
        rows,
    )


async def test_checkins_graded_and_learned_from(pg_pool, bus):
    await candles(pg_pool, NOW - timedelta(minutes=300), 300)
    fake = FakeClaude(call())
    agent = ReviewerAgent(settings(), pg_pool, bus, client=fake)
    [r] = await agent.checkins(NOW)  # gold has no candles: skipped
    assert r["symbol"] == "BTCUSD" and r["bias"] == "up" and r["outcome"] is None
    assert jsonx.loads(r["answers"])["levels"] == "answer to levels"
    sent = fake.calls[0]["messages"][0]["content"]
    assert "What could go wrong" in sent and "this is the first check-in" in sent
    assert "4h trend:" in sent and "No open trades on this symbol." in sent
    assert fake.calls[0]["output_config"]["effort"] == "low"
    # not due again for 10 minutes
    assert await agent.checkins(NOW + timedelta(minutes=5)) == []
    # price runs up through the target: graded "hit" once the hour is over
    await candles(pg_pool, NOW, 30, px=50_000, step=15)
    assert await mj.grade_due(pg_pool, NOW + timedelta(minutes=30)) == 0  # window not over
    assert await mj.grade_due(pg_pool, NOW + timedelta(minutes=62)) == 1
    g = await pg_pool.fetchrow("SELECT * FROM market_checkins WHERE id = $1", r["id"])
    assert g["outcome"] == "hit" and "target 50300" in g["outcome_note"]
    # the next check-in sees its record; a change of view at medium/high confidence is posted
    fake.reply = call("down", 49_800.0, 50_700.0, "high", "15")
    [r2] = await agent.checkins(NOW + timedelta(minutes=63))
    sent = fake.calls[-1]["messages"][0]["content"]
    assert "1 graded calls, 1 hit" in sent and "-> hit: target 50300" in sent
    alerts = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert any(k == "market.checkin" and "view now DOWN (high, was up)" in d["title"]
               for k, d in alerts), alerts  # fmt: skip
    # levels on the wrong side of the price for the bias: marked at once, counted as a miss
    fake.reply = call("up", 49_000.0, 48_000.0)
    [r3] = await agent.checkins(NOW + timedelta(minutes=80))
    assert r3["outcome"] == "bad_levels"
    await mj.grade_due(pg_pool, NOW + timedelta(minutes=200))
    sc = await mj.scorecard(pg_pool, "BTCUSD", 3650)
    assert (sc["calls"], sc["hit"], sc["miss"]) == (2, 1, 1)
    # a window with no candles (the feed was down) is "no_data", left out of the scorecard
    g2 = await pg_pool.fetchrow("SELECT * FROM market_checkins WHERE id = $1", r2["id"])
    assert g2["outcome"] == "no_data"
    # /ask and the digest learn from it
    lines = await mj.context_lines(pg_pool)
    assert any(x.startswith("Market journal BTCUSD") for x in lines)
    assert any("graded calls" in x for x in lines)
    dfake = FakeClaude({"summary": "Calls against the trend missed.", "changes": [],
                        "keep": "Trade with the trend."})  # fmt: skip
    await pg_pool.execute("UPDATE market_checkins SET created_at = now() - interval '1 hour'")
    d = await tr.digest(settings(), pg_pool, 7, client=dfake)
    assert d is not None and "Calls against the trend" in d["text"]
    content = dfake.calls[0]["messages"][0]["content"]
    assert "## Market journal" in content and "BTCUSD" in content and "hit rate" in content
    assert ai is not None
    # every AI call is on the bill (server.sh jarvis-spend): Sonnet check-ins, the Opus digest
    bill = await pg_pool.fetch(
        "SELECT purpose, model, count(*) AS n, sum(cost_usd) AS usd FROM ai_usage"
        " GROUP BY 1, 2 ORDER BY 1"
    )
    assert [(r["purpose"], r["model"], r["n"]) for r in bill] == [
        ("checkin", "claude-sonnet-5-5", 3),
        ("digest", "claude-opus-5-5", 1),
    ]
    assert float(bill[0]["usd"]) == 3 * (2000 * 2 + 500 * 10) / 1_000_000


async def test_gold_closed_daily_cap_and_failures(pg_pool, bus):
    sat = NOW + timedelta(days=3, hours=2)
    for sym in ("BTCUSD", "XAUTUSD"):
        await candles(pg_pool, sat - timedelta(minutes=120), 120, sym=sym)
    fake = FakeClaude(call())
    agent = ReviewerAgent(settings(ai_checkin_daily_limit=1), pg_pool, bus, client=fake)
    got = await agent.checkins(sat)
    assert [r["symbol"] for r in got] == ["BTCUSD"]  # gold shut for the weekend
    assert await agent.checkins(sat + timedelta(minutes=20)) == []  # daily cap of 1
    # a failed check-in is not retried every minute
    agent = ReviewerAgent(settings(), pg_pool, bus, client=FakeClaude(fail=True))
    assert await agent.checkins(sat + timedelta(minutes=40)) == []
    assert agent.stats["failed"] == 1
    agent.client = FakeClaude(call())
    assert await agent.checkins(sat + timedelta(minutes=41)) == []  # still in the 10 min pause
    # off: no check-ins
    off = ReviewerAgent(settings(ai_checkin_enabled=False), pg_pool, bus, client=fake)
    assert await off.checkins(sat + timedelta(hours=2)) == []


def sig(signal="BUY", entry=50_000.0, stop=49_800.0, why="back into a fresh demand zone"):
    return {**call(), "signal": signal, "entry": entry, "stop": stop, "signal_why": why}


async def test_claude_signal_by_the_strategy_of_the_week(pg_pool, bus):
    await candles(pg_pool, NOW - timedelta(minutes=300), 300)
    fake = FakeClaude(sig())
    agent = ReviewerAgent(settings(ai_checkin_symbols="BTCUSD"), pg_pool, bus, client=fake)
    [r] = await agent.checkins(NOW)
    sent = fake.calls[0]["messages"][0]["content"]
    assert "Strategy of the week: OB zones (7m, trailing)" in sent and "Its rules:" in sent
    assert "default until the weekly tune-up" in sent
    msgs = [d for _, k, d in await bus.read(ALERTS) if k == "signal.claude"]
    assert len(msgs) == 1
    p = msgs[0]
    assert p["side"] == "buy" and p["entry"] == 50_000 and p["stop"] == 49_800
    assert p["target_2r"] == 50_400 and p["target_4r"] == 50_800
    assert p["title"].endswith("Claude BUY BTCUSD at 50,000.0 (ob_zones_7m)")
    assert "back into a fresh demand zone" in p["why"]
    call_row = await pg_pool.fetchrow("SELECT * FROM market_calls WHERE source = 'signal.claude'")
    assert call_row["alert_id"] == f"checkin:{r['id']}" and float(call_row["target"]) == 50_400
    # ten minutes later the same BUY again: not sent twice
    await candles(pg_pool, NOW, 12)
    [_] = await agent.checkins(NOW + timedelta(minutes=10))
    assert len([d for _, k, d in await bus.read(ALERTS) if k == "signal.claude"]) == 1
    # a stop on the wrong side or an entry far from the price never goes out
    for bad in (sig(stop=50_200.0), sig(entry=51_000.0, stop=50_800.0), sig("NO_TRADE", 0, 0)):
        c = mj._parse(jsonx.dumps(bad).decode(), "m")
        assert mj.check_signal(c, 50_000.0)
    assert mj.check_signal(mj._parse(jsonx.dumps(sig()).decode(), "m"), 50_000.0) == ""


async def test_claude_signal_doubted_is_graded_but_quiet(pg_pool, bus):
    await candles(pg_pool, NOW - timedelta(minutes=300), 300)
    await pg_pool.execute(
        "INSERT INTO alert_trust (source, trusted, why) VALUES ('signal.claude', false, 'missing')"
    )
    agent = ReviewerAgent(settings(ai_checkin_symbols="BTCUSD"), pg_pool, bus,
                          client=FakeClaude(sig("SELL", 50_000.0, 50_200.0)))  # fmt: skip
    await agent.checkins(NOW)
    assert not [d for _, k, d in await bus.read(ALERTS) if k == "signal.claude"]
    assert (
        await pg_pool.fetchval("SELECT call FROM market_calls WHERE source = 'signal.claude'")
        == "WAIT"
    )


async def test_strategy_of_the_week_from_the_tuneup(pg_pool):
    for name, h1, h2, n in (
        ("mtf_trend", 0.30, 0.25, 80),  # removed: never the week's strategy
        ("ob_bands", 0.5, -0.2, 90),
        ("ob_zones_7m", 0.12, 0.15, 60),
    ):
        await pg_pool.execute(
            "INSERT INTO strategy_tuneups (strategy, days, base, verdict)"
            " VALUES ($1, 180, $2, 'keep')",
            name, jsonx.dumps({"all": {"trades": n, "avg_r": (h1 + h2) / 2}, "first": h1,
                               "second": h2}).decode(),
        )  # fmt: skip
    name, label, why = await mj.strategy_of_week(pg_pool)
    assert name == "ob_zones_7m"  # best in its worse half; ob_bands lost in one
    assert "+0.12R / +0.15R" in why and label.startswith("OB zones")
    # too few trades to judge it: the other one
    await pg_pool.execute(
        "UPDATE strategy_tuneups SET base = jsonb_set(base, '{all,trades}', '10')"
        " WHERE strategy = 'ob_zones_7m'"
    )
    assert (await mj.strategy_of_week(pg_pool))[0] == "ob_bands"


async def test_checkins_slow_down_on_a_busy_plan(pg_pool, bus, monkeypatch):
    from engine.agents import reviewer

    usage = {"windows": [{"name": "5h", "used": 20.0}]}

    async def read(_r):
        return usage

    monkeypatch.setattr(reviewer.claudeusage, "read", read)
    agent = ReviewerAgent(settings(), pg_pool, bus, client=FakeClaude(call()))
    assert await agent.checkin_minutes() == 10
    usage["windows"] = [{"name": "5h", "used": 75.0}]
    assert await agent.checkin_minutes() == 30
    usage["windows"] = [{"name": "5h", "used": 5.0}, {"name": "week", "used": 90.0}]
    assert await agent.checkin_minutes() == 30
