"""The nightly research session end to end: records from the database, two AI rounds (fake),
each idea tested, one row per night, and the spare-usage gate."""

from datetime import UTC, datetime, timedelta

from engine.analysis import research
from engine.tests.integration.test_reviewer_agent import FakeClaude, settings

NOW = datetime(2026, 12, 23, 20, 10, tzinfo=UTC)

IDEAS = {
    "ideas": [
        {"title": "Skip Asia hours", "why": "thin market, fake breaks", "data": "calls",
         "mode": "skip", "hours_utc": [0, 1, 2, 3]},
        {"title": "Only sells", "why": "the trend was down", "data": "calls", "mode": "only",
         "side": "sell"},
    ]
}  # fmt: skip


async def seed(pool):
    for d in range(60):
        for hour, outcome in ((2, "stop"), (15, "target" if d % 3 else "stop")):
            ts = NOW - timedelta(days=61 - d, hours=20 - hour)
            await pool.execute(
                "INSERT INTO market_calls (created_at, source, alert_id, symbol, call, idea_side,"
                " entry, stop, target, agree, against, frames, confidence, outcome, graded_at)"
                " VALUES ($1, 'signal.reversal', $2, 'BTCUSD', 'BUY', 'buy', 100, 99, 102, 3, 1,"
                " 4, 'high', $3, $1)",
                ts, f"a{d}-{hour}", outcome,
            )  # fmt: skip


async def test_session_tests_every_idea_and_saves_the_night(pg_pool):
    await seed(pg_pool)
    fake = FakeClaude(IDEAS)
    run = await research.session(settings(), pg_pool, fake, NOW)
    assert run["status"] == "done"
    assert len(fake.calls) == research.ROUNDS  # two rounds
    assert "Tested so far" in fake.calls[1]["messages"][0]["content"]  # round 2 sees round 1
    assert "signal.reversal" in fake.calls[0]["messages"][0]["content"]
    verdicts = {i["title"]: i["test"]["verdict"] for i in run["ideas"]}
    assert verdicts == {"Skip Asia hours": "holds", "Only sells": "too_few"}
    assert run["note"].startswith("2 of 4 ideas held on 120 records")
    last = await research.latest(pg_pool)
    assert last["night"] == "2026-12-23" and len(last["ideas"]) == 4
    assert "✅ holds · Skip Asia hours" in research.text(last)
    # the AI's cost is booked under its own purpose
    assert await pg_pool.fetchval("SELECT count(*) FROM ai_usage WHERE purpose = 'research'") == 2


async def test_maybe_run_only_on_spare_usage_once_a_night(pg_pool, bus, monkeypatch):
    await seed(pg_pool)
    usage = {"windows": [{"name": "5h", "used": 80.0}]}

    async def read(_redis):
        return usage

    monkeypatch.setattr(research.claudeusage, "read", read)
    fake = FakeClaude(IDEAS)
    args = (settings(), pg_pool, bus.redis, bus.prefix, fake)
    assert await research.maybe_run(*args, now=NOW) is None  # plan busy: waits
    assert fake.calls == []
    usage["windows"] = [{"name": "5h", "used": 10.0}]
    assert await research.maybe_run(*args, now=NOW) is None  # one look per hour
    later = NOW + timedelta(hours=1)
    run = await research.maybe_run(*args, now=later)
    assert run is not None and run["status"] == "done"
    assert await research.maybe_run(*args, now=later + timedelta(hours=1)) is None  # done tonight
    assert await research.maybe_run(*args, now=NOW.replace(hour=12)) is None  # not due by day


async def test_too_few_records(pg_pool):
    run = await research.session(settings(), pg_pool, FakeClaude(IDEAS), NOW)
    assert run["status"] == "too_few" and run["ideas"] == []
