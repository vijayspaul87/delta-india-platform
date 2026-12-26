"""Jarvis's changes on a real database: every change logged and undone only if nothing changed it
since; cards for what only the owner may do (one pending per kind, never one that goes live); the
build list; the feed step carries the change id; the bots tool."""

import json

from engine.common.trading.limits import LimitStore
from engine.common.trading.streams import ALERTS
from engine.jarvis import changes as CH
from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import FakeClaude, settings, text, use


async def run(c, name, args):
    _, out, ok = await T.run_tool(c, name, args)
    assert ok, out
    return out


async def test_a_change_of_a_removed_bot_has_nothing_to_undo(pg_pool, bus):
    for tool, after in (("pause_autopilot", {}), ("hold_setup", {}), ("book_settings", {}),
                        ("pause_strategy", {"mode": "off"})):  # fmt: skip
        cid = await pg_pool.fetchval(
            "INSERT INTO jarvis_changes (tool, symbol, summary, before, after)"
            " VALUES ($1, 'BTCUSD', 'x', '{}', $2::jsonb) RETURNING id",
            tool, json.dumps(after),
        )  # fmt: skip
        ok, why = await CH.undo(pg_pool, cid, "user:vijay")
        assert not ok and "was removed" in why
    # the pause of a strategy that no longer exists: refused, nothing written
    cid = await pg_pool.fetchval(
        "INSERT INTO jarvis_changes (tool, symbol, summary, before, after) VALUES"
        " ('pause_strategy', 'mtf_trend', 'x', '{\"paused\": false}', '{\"paused\": true}')"
        " RETURNING id"
    )
    assert not (await CH.undo(pg_pool, cid, "user:vijay"))[0]


async def test_proposals_one_pending_and_ideas(pg_pool, bus):
    await bus.ensure_group(ALERTS, "t")
    c = T.Ctx(pg_pool, bus, None)
    await LimitStore(pg_pool).set("bad_hours_mode", "block", actor="user:vijay")
    args = {"kind": "risk_limits", "why": "one bad week, not a pattern",
            "changes": {"bad_hours_mode": "warn"}}  # fmt: skip
    assert (await run(c, "propose", args)).startswith("Proposed to the owner (#")
    assert "Already proposed" in await run(c, "propose", args)
    msgs = await bus.read_group("t", "t", [ALERTS], count=10, block_ms=10)
    assert [d["title"] for _, _, k, d in msgs if k == "jarvis.proposal"]
    # nothing here can put anything live
    for kind in ("go_live", "live_risk", "resume"):
        out = await run(c, "propose", {"kind": kind, "symbol": "BTCUSD", "why": "it pays well"})
        assert out.startswith("Unknown kind")
    assert await pg_pool.fetchval("SELECT count(*) FROM jarvis_proposals") == 1

    idea = {"title": "Funding-rate alert", "why": "two longs were hit by funding spikes"}
    assert "build list (#" in await run(c, "suggest_build", idea)
    assert "Already on the build list" in await run(c, "suggest_build", idea)


async def test_feed_step_carries_the_change_for_undo(pg_pool, bus):
    fake = FakeClaude([
        [use("t1", "pause_strategy", {"strategy": "ob_bands",
                                      "reason": "4 stops at the second test"})],
        [text("**What I did:** paused OB bands.")],
    ])  # fmt: skip
    tid = await E.create_task(pg_pool, origin="event", trigger_kind="loss_streak", title="t",
                              prompt="p", model="claude-opus-5-5")  # fmt: skip
    assert await E.Thinker(settings(), pg_pool, bus, fake).work(tid) == "done"
    act = await pg_pool.fetchrow("SELECT * FROM jarvis_steps WHERE kind = 'act'")
    cid = await pg_pool.fetchval("SELECT id FROM jarvis_changes")
    assert f'"change": {cid}' in act["detail"] and '"tier": "safe"' in act["detail"]


async def test_the_bots_tool(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    for strategy, r in (("ob_bands", 2.0), ("ob_bands", -1.0), ("mtf_trend", -1.0),
                        ("jarvis", 0.5)):  # fmt: skip
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit,"
            " risk_usd, setup_id, closed_at, result, r_mult, strategy) VALUES ('paper', 'BTCUSD',"
            " 'buy', 1, 100, 99, 102, 5, 's', now() - interval '2 days', 'closed', $1, $2)",
            r, strategy,
        )  # fmt: skip
    await pg_pool.execute("UPDATE strategies SET paused = true WHERE name = 'ob_zones_7m'")
    out = await run(c, "bots", {})
    assert "(ob_bands): paper; paper: today +0.00R, 7 days 2 trades +1.00R" in out
    assert "(ob_zones_7m): off; no closed trades in 30 days" in out
    assert "(jarvis): your own book; paper:" in out and "mtf_trend" not in out
