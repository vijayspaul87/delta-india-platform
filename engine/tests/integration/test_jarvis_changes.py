"""Jarvis phase 3 on a real database: paper-book changes within limits (live books only less
risk), setup holds, every change logged and undone only if nothing changed it since (undo that
adds live risk is flagged for step-up); proposals for what only the owner may do (go live only
when ready, one pending per kind); the build list; the feed step carries the change id."""

from datetime import UTC, datetime, timedelta

from engine.common.trading.streams import ALERTS
from engine.jarvis import changes as CH
from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import FakeClaude, books, settings, text, use


async def run(c, name, args):
    _, out, ok = await T.run_tool(c, name, args)
    assert ok, out
    return out


async def book(pool, sym="BTCUSD"):
    return await pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = $1", sym)


async def test_paper_book_changes_limits_and_undo(pg_pool, bus):
    await books(pg_pool)
    c = T.Ctx(pg_pool, bus, None)
    out = await run(c, "book_settings", {"symbol": "BTCUSD", "risk_usd": 3,
                                         "max_trades_day": 20,
                                         "reason": "5 losses at $5"})  # fmt: skip
    assert "risk per trade 5 -> 3.0" in out and "trades a day: change it by at most" in out
    assert c.change is not None
    cid = c.change
    b = await book(pg_pool)
    assert float(b["risk_usd"]) == 3 and b["max_trades_day"] == 6 and b["updated_by"] == "jarvis"
    assert "Refused" in await run(c, "book_settings", {"symbol": "BTCUSD", "risk_usd": 2})
    out = await run(c, "book_settings", {"symbol": "BTCUSD", "mode": "live", "reason": "ready"})
    assert "propose(go_live)" in out and (await book(pg_pool))["mode"] == "paper"

    assert c.change is None  # nothing changed, nothing to undo
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", cid)
    assert await CH.adds_risk(pg_pool, ch) is None  # paper: no step-up to undo
    assert await CH.undo(pg_pool, cid, "user:vijay") == (True, f"Undone: {ch['summary']}")
    assert float((await book(pg_pool))["risk_usd"]) == 5
    ok, why = await CH.undo(pg_pool, cid, "user:vijay")
    assert not ok and "Already undone by user:vijay" in why

    # changed by hand since: the undo refuses
    await run(c, "book_settings", {"symbol": "BTCUSD", "risk_usd": 4, "reason": "smaller steps"})
    await pg_pool.execute("UPDATE autopilot_books SET risk_usd = 7 WHERE symbol = 'BTCUSD'")
    ok, why = await CH.undo(pg_pool, c.change, "user:vijay")
    assert not ok and "changed again" in why and float((await book(pg_pool))["risk_usd"]) == 7


async def test_live_book_only_less_risk_and_its_undo_needs_step_up(pg_pool, bus):
    await books(pg_pool)
    await pg_pool.execute("UPDATE autopilot_books SET mode = 'live' WHERE symbol = 'XAUTUSD'")
    c = T.Ctx(pg_pool, bus, None)
    out = await run(c, "book_settings", {"symbol": "XAUTUSD", "risk_usd": 8, "reason": "doing ok"})
    assert "propose(live_risk)" in out and float((await book(pg_pool, "XAUTUSD"))["risk_usd"]) == 5
    out = await run(c, "book_settings", {"symbol": "XAUTUSD", "risk_usd": 2.5, "mode": "paper",
                                         "reason": "three live stops in a row"})  # fmt: skip
    assert "(LIVE)" in out
    b = await book(pg_pool, "XAUTUSD")
    assert b["mode"] == "paper" and float(b["risk_usd"]) == 2.5
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", c.change)
    assert "back LIVE" in await CH.adds_risk(pg_pool, ch)
    # resuming a paused live book is the owner's call
    await pg_pool.execute(
        "UPDATE autopilot_books SET mode = 'live', paused_until = now() + interval '2 hours'"
        " WHERE symbol = 'BTCUSD'"
    )
    args = {"symbol": "BTCUSD", "resume": True, "reason": "market calm"}
    out = await run(c, "book_settings", args)
    assert "propose(resume)" in out and (await book(pg_pool))["paused_until"] is not None


async def test_hold_setup_and_pause_are_undoable(pg_pool, bus):
    await books(pg_pool)
    c = T.Ctx(pg_pool, bus, None)
    out = await run(c, "hold_setup", {"symbol": "XAUTUSD", "setup": "pullback", "hours": 6,
                                      "reason": "gold pullbacks before London lose"})  # fmt: skip
    assert "Held XAUTUSD pullback off" in out
    pb = await pg_pool.fetchrow("SELECT * FROM autopilot_playbook WHERE symbol = 'XAUTUSD'")
    assert pb["state"] == "learning" and pb["hold_until"] > datetime.now(UTC) + timedelta(hours=5)
    assert pb["hold_reason"].startswith("Jarvis:")
    assert (await CH.undo(pg_pool, c.change, "user:vijay"))[0]
    pb = await pg_pool.fetchrow("SELECT * FROM autopilot_playbook WHERE symbol = 'XAUTUSD'")
    assert pb["hold_until"] is None and pb["state"] == "learning"
    # a live book: releasing a hold adds risk back, so Jarvis may not
    await run(c, "hold_setup", {"symbol": "BTCUSD", "setup": "retest", "reason": "two fakeouts"})
    await pg_pool.execute("UPDATE autopilot_books SET mode = 'live' WHERE symbol = 'BTCUSD'")
    out = await run(c, "hold_setup", {"symbol": "BTCUSD", "setup": "retest", "action": "release",
                                      "reason": "fine again"})  # fmt: skip
    assert out.startswith("Refused")
    out = await run(c, "pause_autopilot", {"symbol": "BTCUSD", "hours": 2, "reason": "chop"})
    assert (await book(pg_pool))["paused_until"] is not None
    assert (await CH.undo(pg_pool, c.change, "user:vijay"))[0]
    b = await book(pg_pool)
    assert b["paused_until"] is None and b["pause_reason"] is None


async def test_proposals_only_when_ready_one_pending_and_ideas(pg_pool, bus):
    await books(pg_pool)
    await bus.ensure_group(ALERTS, "t")
    c = T.Ctx(pg_pool, bus, None)
    args = {"kind": "go_live", "symbol": "BTCUSD", "why": "paper book pays well over 60 trades"}
    assert "fails its readiness checks" in await run(c, "propose", args)
    t0 = datetime.now(UTC) - timedelta(days=20)
    for i in range(60):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit,"
            " risk_usd, setup_id, opened_at, closed_at, result, r_mult, strategy)"
            " VALUES ('paper', 'BTCUSD', 'buy', 1, 100, 99, 102, 5, $1, $2, $2, 'closed', $3,"
            " 'autopilot')",
            f"s{i}", t0 + timedelta(hours=i), 2.0 if i % 2 else -1.0,
        )  # fmt: skip
    out = await run(c, "propose", args)
    assert out.startswith("Proposed to the owner (#")
    assert "Already proposed" in await run(c, "propose", args)
    p = await pg_pool.fetchrow("SELECT * FROM jarvis_proposals")
    assert p["status"] == "pending" and p["title"].startswith("Turn the BTCUSD autopilot LIVE")
    msgs = await bus.read_group("t", "t", [ALERTS], count=10, block_ms=10)
    assert [d["title"] for _, _, k, d in msgs if k == "jarvis.proposal"]
    assert (await book(pg_pool))["mode"] == "paper"  # a proposal changes nothing
    out = await run(c, "propose", {"kind": "live_risk", "symbol": "XAUTUSD", "risk_usd": 9,
                                   "why": "gold book is doing fine"})  # fmt: skip
    assert "not live" in out

    idea = {"title": "Funding-rate alert", "why": "two longs were hit by funding spikes"}
    assert "build list (#" in await run(c, "suggest_build", idea)
    assert "Already on the build list" in await run(c, "suggest_build", idea)


async def test_feed_step_carries_the_change_for_undo(pg_pool, bus):
    await books(pg_pool)
    fake = FakeClaude([
        [use("t1", "hold_setup", {"symbol": "BTCUSD", "setup": "pullback",
                                  "reason": "4 stops at the second test"})],
        [text("**What I did:** held BTC pullbacks off for 24 h.")],
    ])  # fmt: skip
    tid = await E.create_task(pg_pool, origin="event", trigger_kind="loss_streak", title="t",
                              prompt="p", model="claude-opus-5-5")  # fmt: skip
    assert await E.Thinker(settings(), pg_pool, bus, fake).work(tid) == "done"
    act = await pg_pool.fetchrow("SELECT * FROM jarvis_steps WHERE kind = 'act'")
    cid = await pg_pool.fetchval("SELECT id FROM jarvis_changes")
    assert f'"change": {cid}' in act["detail"] and '"tier": "paper"' in act["detail"]
