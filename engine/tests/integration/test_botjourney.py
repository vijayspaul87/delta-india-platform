"""Where each bot is in its loop, and the history of its settings with what each change did."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import botjourney as B
from engine.jarvis import tools as T
from engine.strategies.registry import KEPT, SCHEMAS

NOW = datetime.now(UTC)


def ago(days):
    return NOW - timedelta(days=days)


@pytest.fixture
async def pool(pg_pool):
    for t in ("bot_trades", "jarvis_proposals", "paper_tuning_log", "paper_tuning_runs"):
        await pg_pool.execute(f"DELETE FROM {t}")  # noqa: S608
    await pg_pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false, params = $1::jsonb,"
        " paper_params = $1::jsonb WHERE name = ANY($2::text[])",
        json.dumps({"trail_atr": 10.0}), list(KEPT),
    )  # fmt: skip
    return pg_pool


async def trades(pool, n, r, days, name="ob_bands"):
    for i in range(n):
        await pool.execute(
            "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry,"
            " stop_loss, take_profit, opened_at, filled_at, closed_at, result, r_mult, risk_usd)"
            " VALUES ($1, $2, 'BTCUSD', 'buy', 'paper', 1, 100, 99, 102, $3, $3, $3, 'sl', $4, 1)",
            f"t{name}{days}{r}{i}", name, ago(days), r,
        )  # fmt: skip


async def tuned(pool, days, to, undone_days=None):
    ev = {"title": f"OB bands (vj_bayes_ob): trailing stop (ATR) 10 -> {to}", "why": "tested",
          "best": {"knob": "trail_atr", "to": to}}  # fmt: skip
    undone = undone_days is not None
    await pool.execute(
        "INSERT INTO paper_tuning_log (strategy, ts, before, after, evidence, undone, undone_at,"
        " undone_by) VALUES ('ob_bands', $1, $2::jsonb, $3::jsonb, $4::jsonb, $5, $6, $7)",
        ago(days), json.dumps({"trail_atr": 10.0}), json.dumps({"trail_atr": to}), json.dumps(ev),
        undone, ago(undone_days) if undone else None, "user:me" if undone else None,
    )  # fmt: skip
    if not undone:
        await pool.execute(
            "UPDATE strategies SET paper_params = $1::jsonb, paper_updated_at = $2"
            " WHERE name = 'ob_bands'",
            json.dumps({"trail_atr": to}), ago(days),
        )  # fmt: skip


async def bots(pool):
    return {b["strategy"]: b for b in (await B.board(pool, NOW))["bots"]}


async def test_the_phases(pool):
    b = await bots(pool)
    assert list(b) == list(KEPT) and {x["phase"] for x in b.values()} == {"trade"}
    # a bot without a settings form is never tuned, and says so
    assert [n for n in KEPT if not b[n]["tuned"]] == [n for n in KEPT if n not in SCHEMAS]
    await pool.execute(
        "INSERT INTO paper_tuning_runs (day, ts) VALUES ($1, $2)", NOW.date(), NOW
    )  # fmt: skip
    b = await bots(pool)
    assert b["ob_bands"]["phase"] == "check" and b["confluence_wide"]["phase"] == "trade"
    res = [{"strategy": "ob_bands", "verdict": "changed", "note": "trail 10 -> 8", "change": 1}]
    await pool.execute(
        "UPDATE paper_tuning_runs SET status = 'done', results = $1::jsonb", json.dumps(res)
    )
    await tuned(pool, 0.1, 8.0)
    b = (await bots(pool))["ob_bands"]
    assert b["phase"] == "improve" and b["last_check"]["verdict"] == "changed"
    await trades(pool, 3, 0.5, 0.05)
    b = (await bots(pool))["ob_bands"]
    assert (b["phase"], b["done"], b["need"]) == ("prove", 3, 10)
    await pool.execute(
        "INSERT INTO jarvis_proposals (kind, symbol, args, title, why, evidence, expires_at)"
        " VALUES ('strategy_params', 'ob_bands', '{}', 'Copy to live', 'w', '',"
        " now() + interval '1 day')"
    )
    b = (await bots(pool))["ob_bands"]
    assert b["phase"] == "prove" and b["card"]["title"] == "Copy to live"
    await pool.execute("UPDATE strategies SET paused = true WHERE name = 'ob_bands'")
    assert (await bots(pool))["ob_bands"]["phase"] == "off"
    assert "Off: no paper trades and no nightly test" in B.text(await B.board(pool, NOW))


async def test_did_a_change_help(pool):
    await trades(pool, 10, -0.5, 20)
    await tuned(pool, 15, 8.0)
    await trades(pool, 10, 0.4, 10)
    (h,) = (await bots(pool))["ob_bands"]["history"]
    assert h["title"] == "trailing stop (ATR) 10 -> 8.0" and h["who"] == "the app"
    assert h["before"] == {"trades": 10, "avg_r": -0.5} and h["since"]["avg_r"] == 0.4
    assert h["helped"] == "better" and h["can_undo"]
    # an undone change ends when it was undone: later trades are not its own
    await tuned(pool, 5, 6.0, undone_days=3)
    await trades(pool, 2, 1.0, 4)
    await trades(pool, 5, -1.0, 1)
    h = (await bots(pool))["ob_bands"]["history"]
    assert h[0]["undone_by"] == "you" and h[0]["since"] == {"trades": 2, "avg_r": 1.0}
    assert h[0]["helped"] == "early" and h[1]["since"]["trades"] == 10


async def test_by_hand_and_on_off(pool):
    async def audit(action, before, after, actor="user:me", target="ob_zones_7m"):
        await pool.execute(
            "INSERT INTO audit_log (actor, action, target, details) VALUES ($1, $2, $3, $4::jsonb)",
            actor, action, target, json.dumps({"before": before, "after": after, "ip": "x"}),
        )  # fmt: skip

    await audit("api.strategy_params", {"trail_atr": 10.0}, {"trail_atr": 12.0})
    await audit("api.strategy_params", {"trail_atr": 12.0}, {"trail_atr": 12.0})  # nothing changed
    await audit("api.strategy_state", {"state": "paper", "paused": False}, {"paused": True})
    await pool.execute(
        "INSERT INTO jarvis_changes (tool, symbol, summary, before, after) VALUES"
        " ('pause_strategy', 'ob_zones_7m', 'paused strategy ob_zones_7m: four losses', '{}', '{}')"
    )
    h = (await bots(pool))["ob_zones_7m"]["history"]
    assert sorted((x["who"], x["title"], x["scope"]) for x in h) == [
        ("Jarvis", "Paused", ""), ("you", "Paused", ""),
        ("you", "trailing stop (ATR) 10.0 -> 12.0", "live"),
    ]  # fmt: skip
    b = await B.board(pool)
    assert (b["tuned_30d"], b["by_hand_30d"], b["live_30d"]) == (0, 1, 1)
    _, said, ok = await T.run_tool(T.Ctx(pool, None, None), "bot_journey", {})
    assert ok and "trailing stop (ATR) 10.0 -> 12.0 (live)" in said
    assert "The nightly tuner does not touch it" in said


def test_better_needs_enough_trades():
    few, many = {"trades": 9, "avg_r": 1.0}, {"trades": 10, "avg_r": 0.0}
    assert B.helped(many, few) == B.helped(few, many) == "early"
    assert B.helped(many, {"trades": 10, "avg_r": 0.02}) == "same"
    assert B.helped(many, {"trades": 10, "avg_r": -0.2}) == "worse"
