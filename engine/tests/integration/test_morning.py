"""The morning verdict on a real database and Redis: once a day, from 06:00 IST, and Jarvis's
tool says the same."""

from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import morning
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T


def at(hour, minute):
    return datetime.now(UTC).replace(hour=hour, minute=minute, second=0, microsecond=0)


async def add_duel(pool, key, when):
    await pool.execute(
        "INSERT INTO challenge_duels (trade_key, symbol, side, you_r, app_r, winner, call_id,"
        " created_at) VALUES ($1, 'BTCUSD', 'buy', 1.5, -1, 'you', 1, $2)", key, when,
    )  # fmt: skip


async def cards(bus):
    return [d for _, k, d in await bus.read(ALERTS) if k == morning.KIND]


async def test_sent_once_a_day_and_only_in_the_morning(pg_pool, bus):
    start, end = morning.yesterday(at(0, 31))
    await add_duel(pg_pool, "yesterday", start + timedelta(hours=3))
    await add_duel(pg_pool, "today", end + timedelta(minutes=1))
    assert await morning.daily(pg_pool, bus, at(0, 29)) is None  # before 06:00 IST
    assert await morning.daily(pg_pool, bus, at(12, 0)) is None  # too late for a morning card
    first = await morning.daily(pg_pool, bus, at(0, 31))
    assert await morning.daily(pg_pool, bus, at(0, 32)) is None
    assert await morning.daily(pg_pool, bus, at(5, 0)) is None
    sent = await cards(bus)
    assert len(sent) == 1 and sent[0]["note"] == first and sent[0]["severity"] == "info"
    assert "you won 1, the app won 0" in first  # yesterday's duel only
    # the next day it goes out again
    assert await morning.daily(pg_pool, bus, at(0, 31) + timedelta(days=1)) is not None
    assert len(await cards(bus)) == 2


async def test_a_failure_is_tried_again(pg_pool, bus, monkeypatch):
    async def boom(*_a):
        raise RuntimeError("db")

    with monkeypatch.context() as m:
        m.setattr(morning, "build", boom)
        with pytest.raises(RuntimeError):
            await morning.daily(pg_pool, bus, at(0, 31))
    assert await cards(bus) == []
    assert await morning.daily(pg_pool, bus, at(0, 32)) is not None


async def test_paper_change_waits_and_jarvis_says_the_same(pg_pool, bus):
    await pg_pool.execute(
        "UPDATE strategies SET paper_params = '{\"a\": 2}' WHERE name = 'ob_bands'"
    )
    await pg_pool.execute(
        "INSERT INTO paper_tuning_log (strategy, before, after, evidence) VALUES ('ob_bands',"
        ' \'{}\', \'{"a": 2}\', \'{"title": "OB bands (vj_bayes_ob): a 1 to 2", "why": "w"}\')'
    )
    text = await morning.build(pg_pool)
    assert "Keep or undo paper change #" in text and "OB bands (vj_bayes_ob): a 1 to 2" in text
    tier, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "morning_verdict", {})
    assert (tier, ok) == ("read", True) and said == text
