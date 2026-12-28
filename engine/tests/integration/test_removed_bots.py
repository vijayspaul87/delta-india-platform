"""Migration 0079: the stopped bots are gone, their trades and the kept bots are not."""

from pathlib import Path

import pytest

import engine.db
from engine.agents.setups.bot import Bot
from engine.strategies.registry import KEPT, SCHEMAS

SQL = Path(next(iter(engine.db.__path__))) / "migrations" / "0079_remove_stopped_bots.sql"


@pytest.mark.as_shipped
async def test_only_the_bots_under_test_are_left(pg_pool):
    rows = await pg_pool.fetch("SELECT name, paused FROM strategies WHERE state <> 'research'")
    assert {r["name"] for r in rows} == {*KEPT, "conviction_4h", "conviction_calm"}
    assert not any(r["paused"] for r in rows)
    assert set(SCHEMAS) <= {r["name"] for r in rows}
    assert await pg_pool.fetchval("SELECT mode FROM bot_config") == "off"


async def test_an_open_trade_is_handed_over_and_the_history_stays(pg_pool, bus):
    await pg_pool.execute(
        "INSERT INTO strategies (name, state) VALUES ('mtf_trend', 'paper'), ('autopilot', 'paper')"
    )
    await pg_pool.execute(
        "INSERT INTO strategy_state (name, state) VALUES ('mtf_trend', '{}'::jsonb)"
    )
    await pg_pool.execute("UPDATE bot_config SET mode = 'paper', risk_usd = 7")
    ins = (
        "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry, stop_loss,"
        " take_profit, risk_usd, opened_at, filled_at, closed_at, runner_managed, trail)"
        " VALUES ($1, $2, 'BTCUSD', 'buy', 'paper', 10, 50000, 49900, 80000, 5,"
        " now() - interval '3 hours', now() - interval '3 hours', $3::timestamptz, true,"
        " '{\"stop0\": 49500}'::jsonb) RETURNING id"
    )
    mine = await pg_pool.fetchval(ins, "a", "mtf_trend", None)
    kept = await pg_pool.fetchval(ins, "b", "ob_bands", None)
    # below the stop as it stands now, two hours ago, when the stop was still lower
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD', '1m', date_trunc('minute', now() - interval '2 hours'),"
        " 49800, 49850, 49700, 49800, 1, 't')"
    )
    await pg_pool.execute(
        "INSERT INTO jarvis_proposals (kind, symbol, args, title, why, evidence, expires_at)"
        " VALUES ('go_live', 'BTCUSD', '{}', 't', 'w', '', now() + interval '1 day'),"
        " ('risk_limits', '*', '{}', 't', 'w', '', now() + interval '1 day')"
    )
    await pg_pool.execute(SQL.read_text())

    t = {r["id"]: r for r in await pg_pool.fetch("SELECT * FROM bot_trades")}
    assert not t[mine]["runner_managed"] and t[mine]["trail"] is None
    assert t[kept]["runner_managed"] and t[kept]["trail"] is not None  # its runner has it
    assert await Bot(pg_pool, bus).manage() == []  # not closed on the old candle
    # from here on the manager closes it at its stop
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " SELECT 'BTCUSD', '1m', date_trunc('minute', now()) + make_interval(mins => i),"
        " 49950, 49960, 49850, 49900, 1, 't' FROM generate_series(1, 2) i"
    )
    [closed] = await Bot(pg_pool, bus).manage()
    assert closed["id"] == mine and closed["result"] == "sl"

    left = {r["name"] for r in await pg_pool.fetch("SELECT name FROM strategies")}
    assert "mtf_trend" not in left and "autopilot" not in left and "ob_bands" in left
    assert await pg_pool.fetchval("SELECT count(*) FROM bot_trades") == 2
    cfg = await pg_pool.fetchrow("SELECT mode, risk_usd FROM bot_config")
    assert cfg["mode"] == "off" and cfg["risk_usd"] == 7
    cards = {r["kind"]: r["status"] for r in await pg_pool.fetch("SELECT * FROM jarvis_proposals")}
    assert cards == {"go_live": "expired", "risk_limits": "pending"}


async def test_key_levels_are_rebuilt_once_a_day(pg_pool):
    import math

    from engine.analysis import keylevels

    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD', '1m', date_trunc('minute', now()) - make_interval(mins => $1),"
        " $2::float8, $2::float8 + 5, $2::float8 - 5, $2::float8, 1, 't')",
        [(i, 50_000 + 500 * math.sin(i / 700)) for i in range(1, 20 * 1440)],
    )
    assert await keylevels.refresh(pg_pool, ["BTCUSD", "XAUTUSD"]) == 1  # gold: no candles
    assert await keylevels.load(pg_pool, "BTCUSD")
    assert await keylevels.refresh(pg_pool, ["BTCUSD"]) == 0  # fresh
    await pg_pool.execute("UPDATE key_levels SET updated_at = now() - interval '25 hours'")
    assert await keylevels.refresh(pg_pool, ["BTCUSD"]) == 1
