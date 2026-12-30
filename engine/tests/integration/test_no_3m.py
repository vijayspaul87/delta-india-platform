"""Migration 0090: 3m is gone from the saved settings, everything else in them stays."""

import json
from pathlib import Path

import pytest

import engine.db
from engine.analysis.entry import StrategyParams, load_params

SQL = (Path(next(iter(engine.db.__path__))) / "migrations" / "0090_no_3m.sql").read_text()


async def test_bots_move_to_7m(pg_pool):
    await pg_pool.execute(
        "INSERT INTO strategies (name, state, params, description) VALUES"
        " ('on3', 'paper', '{\"ltf_minutes\": 3, \"trail_atr\": 9}', 'zones, 3m entries'),"
        " ('on15', 'paper', '{\"ltf_minutes\": 15}', 'other')"
    )
    await pg_pool.execute(SQL)
    rows = await pg_pool.fetch(
        "SELECT params, state, description FROM strategies WHERE name LIKE 'on%' ORDER BY name DESC"
    )
    got = [json.loads(r["params"]) if isinstance(r["params"], str) else r["params"] for r in rows]
    assert got == [{"ltf_minutes": 7, "trail_atr": 9}, {"ltf_minutes": 15}]
    assert rows[0]["state"] == "paper" and rows[0]["description"] == "zones, 7m entries"


@pytest.mark.parametrize(
    ("saved", "want"),
    [
        ({"entry_ema_3m": 30, "filter_ema_5m": 50, "trigger_minutes": 3, "direction": "long"},
         {"entry_ema": 30, "filter_ema": 50, "trigger_minutes": 7, "direction": "long"}),
        ({"trigger_minutes": 5, "valid_min": 20}, {"trigger_minutes": 5, "valid_min": 20}),
        ({}, {}),
    ],
)  # fmt: skip
async def test_the_pullback_settings_keep_their_values(pg_pool, saved, want):
    await pg_pool.execute(
        "UPDATE bot_config SET params = $1::jsonb WHERE id = 1", json.dumps(saved)
    )
    await pg_pool.execute(SQL)
    await pg_pool.execute(SQL)  # a second run changes nothing
    assert await load_params(pg_pool) == StrategyParams(**want)
