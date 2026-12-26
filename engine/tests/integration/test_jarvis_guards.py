"""Jarvis and the owner's own trading guards, on a real database: it reads the report card,
the edge check and each position's trail / part-profit plan; on its own it may only add
protection (trail / part profit ON, stricter losing hours or edge guard, pause a strategy),
each logged and undoable (undoing a stricter guard or a pause needs step-up); anything looser
is a proposal card that changes nothing."""

from engine.common.trading.limits import LimitStore
from engine.jarvis import changes as CH
from engine.jarvis import tools as T


async def run(c, name, args):
    _, out, ok = await T.run_tool(c, name, args)
    assert ok, out
    return out


async def own_long(pool, stop=True):
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 10, 50000, '{}')"
    )
    if stop:
        await pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, size,"
            " stop_price, state, raw) VALUES (1, 'manual', 'BTCUSD', 'sell', 'market_order',"
            " 'stop_loss_order', 10, 49500, 'open', '{}')"
        )


async def plan(pool):
    return await pool.fetchrow("SELECT * FROM position_plans WHERE symbol = 'BTCUSD'")


async def test_plan_on_for_own_position_shown_and_undone(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    out = await run(c, "my_position_plan", {"symbol": "BTCUSD", "turn": "trail", "reason": "locks"})
    assert "No open BTCUSD" in out
    await own_long(pg_pool, stop=False)
    out = await run(c, "my_position_plan", {"symbol": "BTCUSD", "turn": "trail", "reason": "locks"})
    assert "no stop-loss" in out and await plan(pg_pool) is None
    await own_long_stop(pg_pool)
    out = await run(c, "my_position_plan", {"symbol": "BTCUSD", "turn": "trail",
                                            "reason": "up 1R, lock it"})  # fmt: skip
    assert "trail stop is ON" in out
    p = await plan(pg_pool)
    assert p["trail"] is True and p["partial"] is None and p["side"] == 1 and p["seen_open"]
    cid = c.change
    out = await run(c, "positions", {})
    assert "BTCUSD: trail stop ON, part profit off (50% at +1R)" in out
    assert "already on" in await run(c, "my_position_plan", {"symbol": "BTCUSD", "turn": "trail",
                                                             "reason": "again!"})  # fmt: skip
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", cid)
    assert await CH.adds_risk(pg_pool, ch) is None
    assert (await CH.undo(pg_pool, cid, "user:vijay"))[0]
    assert await plan(pg_pool) is None  # there was no plan before

    # part profit on an existing plan; undo puts the old values back
    await pg_pool.execute(
        "INSERT INTO position_plans (symbol, side, trail, set_by) VALUES ('BTCUSD', 1, true, 'me')"
    )
    await run(c, "my_position_plan", {"symbol": "BTCUSD", "turn": "partial", "reason": "bank half"})
    assert (await plan(pg_pool))["partial"] is True
    assert (await CH.undo(pg_pool, c.change, "user:vijay"))[0]
    p = await plan(pg_pool)
    assert p["partial"] is None and p["trail"] is True


async def own_long_stop(pool):
    await pool.execute(
        "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, size,"
        " stop_price, state, raw) VALUES (1, 'manual', 'BTCUSD', 'sell', 'market_order',"
        " 'stop_loss_order', 10, 49500, 'open', '{}')"
    )


async def test_guards_only_tighten_and_undo_needs_step_up(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    store = LimitStore(pg_pool)
    await store.set("bad_hours", "14", actor="user:vijay")
    out = await run(c, "tighten_my_guards", {"add_hours": "22-1", "bad_hours_mode": "block",
                                             "my_trail_all": True,
                                             "reason": "lost $40 late at night"})  # fmt: skip
    assert out.startswith("Done (change #")
    lim = await store.load(None)
    assert lim.bad_hours == "0,1,14,22,23" and lim.bad_hours_mode == "block" and lim.my_trail_all
    cid = c.change
    out = await run(c, "tighten_my_guards", {"bad_hours_mode": "warn", "reason": "softer now"})
    assert "loosens a guard" in out and (await store.load(None)).bad_hours_mode == "block"
    assert "Nothing to change" in await run(
        c, "tighten_my_guards", {"add_hours": "23", "reason": "again"}
    )
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", cid)
    assert "loosening your guards back" in await CH.adds_risk(pg_pool, ch)
    assert (await CH.undo(pg_pool, cid, "user:vijay"))[0]
    lim = await store.load(None)
    assert lim.bad_hours == "14" and lim.bad_hours_mode == "off" and not lim.my_trail_all

    # leave_external_positions: Jarvis may switch it OFF (protection back), never on
    out = await run(c, "tighten_my_guards", {"leave_external_positions": True, "reason": "asked"})
    assert "loosens a guard" in out
    await store.set("leave_external_positions", True, actor="user:vijay")
    await run(c, "tighten_my_guards", {"leave_external_positions": False, "reason": "big move"})
    assert not (await store.load(None)).leave_external_positions

    # changed by hand since: nothing undone
    await run(c, "tighten_my_guards", {"edge_guard": "pause", "reason": "two bots fading"})
    await store.set("edge_guard", "off", actor="user:vijay")
    ok, why = await CH.undo(pg_pool, c.change, "user:vijay")
    assert not ok and "changed again" in why


async def test_pause_strategy_and_its_undo(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    await pg_pool.execute("INSERT INTO strategies (name, paused) VALUES ('ob_zones', false)")
    assert "no strategy switch" in await run(
        c, "pause_strategy", {"strategy": "autopilot", "reason": "fading"}
    )
    assert "No strategy" in await run(c, "pause_strategy", {"strategy": "nope", "reason": "x" * 5})
    out = await run(c, "pause_strategy", {"strategy": "ob_zones", "reason": "edge fading -0.4R"})
    assert out.startswith("Paused ob_zones")
    assert await pg_pool.fetchval("SELECT paused FROM strategies WHERE name = 'ob_zones'")
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", c.change)
    assert "resuming the ob_zones strategy" == await CH.adds_risk(pg_pool, ch)
    assert (await CH.undo(pg_pool, c.change, "user:vijay"))[0]
    assert not await pg_pool.fetchval("SELECT paused FROM strategies WHERE name = 'ob_zones'")


async def test_looser_is_a_card_and_reads(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    store = LimitStore(pg_pool)
    await store.set("bad_hours_mode", "block", actor="user:vijay")
    why = "the 14:00 losses were one bad week"
    out = await run(c, "propose", {"kind": "risk_limits", "why": why,
                                   "changes": {"bad_hours_mode": "warn"}})  # fmt: skip
    assert out.startswith("Proposed to the owner (#")
    p = await pg_pool.fetchrow("SELECT * FROM jarvis_proposals")
    assert p["kind"] == "risk_limits" and p["symbol"] == "*"
    assert p["title"] == "Change your guards: bad_hours_mode block -> warn"
    assert (await store.load(None)).bad_hours_mode == "block"  # a card changes nothing
    out = await run(c, "propose", {"kind": "risk_limits", "why": why,
                                   "changes": {"max_leverage": 100}})  # fmt: skip
    assert "only from" in out
    out = await run(c, "propose", {"kind": "plan_off", "why": why, "position": "BTCUSD",
                                   "turn": "trail"})  # fmt: skip
    assert "No open BTCUSD" in out
    await own_long(pg_pool)
    out = await run(c, "propose", {"kind": "plan_off", "why": why, "position": "BTCUSD",
                                   "turn": "partial"})  # fmt: skip
    assert out.startswith("Proposed")

    assert "No closed trades" in await run(c, "report_card", {"days": 30})
    out = await run(c, "edge_check", {})
    assert "guard: alert" in out and "no closed bot trades yet" in out


async def test_the_pullback_bot_can_be_paused_and_put_back(pg_pool, bus):
    """It is not a row of `strategies`: pause_strategy('pullback') used to answer "No strategy"."""
    c = T.Ctx(pg_pool, bus, None)
    await pg_pool.execute("UPDATE bot_config SET mode = 'paper'")
    out = await run(c, "pause_strategy", {"strategy": "pullback_3m", "reason": "five stops today"})
    assert "pullback bot is off (was paper" in out
    assert await pg_pool.fetchval("SELECT mode FROM bot_config") == "off"
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", c.change)
    assert await CH.adds_risk(pg_pool, ch) is None  # back to paper: no money
    assert (await CH.undo(pg_pool, c.change, "user:vijay"))[0]
    assert await pg_pool.fetchval("SELECT mode FROM bot_config") == "paper"
    await pg_pool.execute("UPDATE bot_config SET mode = 'live'")
    await run(c, "pause_strategy", {"strategy": "pullback", "reason": "five stops today"})
    ch = await pg_pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", c.change)
    assert "resuming" in await CH.adds_risk(pg_pool, ch)  # back to live: step-up


async def test_position_risk_cap_tightens_only(pg_pool, bus):
    c = T.Ctx(pg_pool, bus, None)
    why = "one stop cost 42 percent"
    out = await run(c, "tighten_my_guards", {"position_risk_mode": "block", "reason": why})
    assert out.startswith("Done")
    assert "loosens" in await run(c, "tighten_my_guards",
                                  {"max_position_risk_pct": 5, "reason": why})  # fmt: skip
    assert "loosens" in await run(c, "tighten_my_guards",
                                  {"position_risk_mode": "warn", "reason": why})  # fmt: skip
    lim = await LimitStore(pg_pool).load(None)
    assert lim.position_risk_mode == "block" and lim.max_position_risk_pct == 1
