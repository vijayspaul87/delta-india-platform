"""Jarvis's own book on a real database: a paper trade opens at the last price, sized to the
book's risk, with its reasons; the guards refuse a second open trade, a bad stop, the daily cap
and a halted circuit breaker; the paper bot closes it at the stop and records R; the record
and readiness come from those trades; second opinions are graded against how trades ended.
Stage 2: a record that passes readiness puts one "I'm ready" card up. Stage 3: once the owner
turned the book live, the same tool sends an order intent (origin jarvis, market + bracket)
through Risk -> Execution; the fill and the bracket's exit are followed and graded in R, and
three live losses put the book back to paper."""

from datetime import UTC, datetime, timedelta

from engine.agents.setups.bot import Bot
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.jarvis import book
from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import settings
from engine.tests.integration.test_jarvis_watch import minutes


async def products(pool):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (1, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}'),"
        " (2, 'XAUTUSD', 'perpetual_futures', 'live', 0.01, 0.01, '{}') ON CONFLICT DO NOTHING"
    )


async def test_open_guard_close_and_record(pg_pool, bus):
    c0 = T.Ctx(pg_pool, bus, None, settings=settings())
    await minutes(pg_pool, "BTCUSD", [50_000.0] * 5)
    plan = {"symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
            "setup": "other", "reason": "x"}  # fmt: skip
    no = await T.run_tool(c0, "take_trade", plan)
    assert "no contract details for BTCUSD" in no[1]
    await products(pg_pool)
    c = T.Ctx(pg_pool, bus, None, settings=settings())
    _, out, ok = await T.run_tool(c, "take_trade", {
        "symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
        "setup": "key_level_bounce", "reason": "held the 50k level twice"})  # fmt: skip
    assert ok and out.startswith("PAPER trade opened") and "1.6R" in out and "no order" in out
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'jarvis'")
    assert t["mode"] == "paper" and t["size"] == 10 and float(t["risk_usd"]) == 5.0
    ctx = book._ctx(t["context"])
    assert ctx["setup"] == "key_level_bounce" and ctx["rr"] == 1.6 and ctx["reason"]

    async def refused(**kw):
        args = {"symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
                "setup": "other", "reason": "x", **kw}  # fmt: skip
        return (await T.run_tool(c, "take_trade", args))[1]

    assert "already have an open BTCUSD" in await refused()
    await pg_pool.execute("UPDATE bot_trades SET closed_at = now() WHERE id = $1", t["id"])
    assert "stop must be below" in await refused(stop=50_100)
    assert "need at least 1.2R" in await refused(target=50_300)
    assert "keep it 0.1-5" in await refused(stop=49_990, target=50_100)
    assert "the cap is 1" in (await T.run_tool(T.Ctx(pg_pool, bus, None,
        settings=settings(jarvis_paper_max_day=1)), "take_trade", {
        "symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800, "setup": "other",
        "reason": "x"}))[1]  # fmt: skip
    await pg_pool.execute("UPDATE bot_trades SET closed_at = NULL WHERE id = $1", t["id"])

    # the paper bot closes it at the stop and records R for Jarvis's book
    m0 = t["opened_at"].replace(second=0, microsecond=0)
    await pg_pool.executemany(  # the hit bar, then one more (the newest bar is still forming)
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD', '1m', $1, 49800, 49800, $2, 49450, 1, 'test')",
        [(m0 + timedelta(minutes=1), 49_400), (m0 + timedelta(minutes=2), 49_450)],
    )
    await Bot(pg_pool, bus).manage()
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert t["result"] == "sl" and float(t["r_mult"]) < -0.99  # -1R and the fees

    rec = await book.record(pg_pool)
    assert rec["trades"] == 1 and rec["total_r"] < -1 and not rec["ready"]
    assert rec["by_setup"][0]["setup"] == "key_level_bounce" and rec["open"] == []
    assert any(ch["name"] == "trades" and not ch["ok"] for ch in rec["checks"])
    _, out, _ = await T.run_tool(c, "my_book", {})
    assert "1 closed trades" in out and "not yet" in out and "key_level_bounce 1 trades" in out


async def test_a_halted_circuit_refuses_and_paper_is_off_switchable(pg_pool, bus):
    await products(pg_pool)
    await minutes(pg_pool, "XAUTUSD", [4000.0] * 5)
    now = datetime.now(UTC)
    for i in range(3):  # three losses in a row: cooldown
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, r_mult)"
            " VALUES ('paper', 'jarvis', 'XAUTUSD', 'buy', 1, 4000, 3990, 4020, 5, $1, $2, $2,"
            " 'sl', -1)",
            f"x{i}", now - timedelta(minutes=10 - i),  # all today, whatever the hour
        )  # fmt: skip
    s = settings()
    try:
        await book.open_trade(pg_pool, bus, s, symbol="XAUTUSD", side="buy", stop=3990,
                              target=4020, setup="other", reason="x")  # fmt: skip
        raise AssertionError("should be refused")
    except book.Refused as e:
        assert "circuit breaker says HALTED" in str(e) and "daily_loss" in str(e)
    try:
        off = settings(jarvis_paper=False)
        await book.open_trade(pg_pool, bus, off, symbol="XAUTUSD", side="buy", stop=3990,
                              target=4020, setup="other", reason="x")  # fmt: skip
        raise AssertionError("should be refused")
    except book.Refused as e:
        assert "turned off" in str(e)


async def test_second_opinions_are_graded(pg_pool, bus):
    async def trade(r):
        return await pg_pool.fetchval(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, closed_at, result, r_mult) VALUES ('paper',"
            " 'autopilot', 'BTCUSD', 'buy', 1, 100, 99, 102, 5, $1, now(), 'closed', $2)"
            " RETURNING id",
            f"v{r}", r,
        )  # fmt: skip

    for verdict, r in (("AGREE", 1.5), ("AGREE", -1.0), ("DISAGREE", -1.0), ("CAUTION", 2.0)):
        tid = await E.create_task(pg_pool, origin="event", trigger_kind="setup_BTCUSD",
                                  title="Setup", prompt="p", model="m",
                                  detail={"trade_id": await trade(r), "symbol": "BTCUSD",
                                          "strategy": "autopilot"})  # fmt: skip
        await pg_pool.execute(
            "UPDATE jarvis_tasks SET status = 'done', answer = $2 WHERE id = $1",
            tid, f"**Verdict:** {verdict}: because\n**Watch:** 50k",
        )  # fmt: skip
        assert await book.save_verdict(pg_pool, tid) == verdict
    v = await book.verdict_score(pg_pool)
    assert v["text"] == "AGREE right 1 of 2, DISAGREE right 1 of 1 (67% right)"
    assert (v["agree"], v["agree_right"], v["disagree"], v["disagree_right"]) == (2, 1, 1, 1)
    assert v["accuracy"] == 0.667
    assert book.parse_verdict("verdict - disagree, too late") == "DISAGREE"
    assert book.parse_verdict("no verdict here") is None


async def paper_record(pool, n=60):
    """A record that passes every readiness check: n trades, mostly +1.5R."""
    t0 = datetime.now(UTC) - timedelta(days=30)
    await pool.executemany(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, closed_at, result, r_mult)"
        " VALUES ('paper', 'jarvis', 'BTCUSD', 'buy', 1, 100, 99, 102, 5, $1, $2, $2, $3, $4)",
        [(f"p{i}", t0 + timedelta(hours=i), "tp" if i % 3 else "sl", 1.5 if i % 3 else -1.0)
         for i in range(n)],
    )  # fmt: skip


async def test_ready_card_once_then_live_order_fill_exit_and_back_to_paper(pg_pool, bus):
    assert await book.propose_ready(pg_pool, bus) is None  # no record: not ready
    await paper_record(pg_pool)
    rec = await book.record(pg_pool)
    assert rec["ready"] and rec["mode"] == "paper", rec["checks"]
    pid = await book.propose_ready(pg_pool, bus)
    p = await pg_pool.fetchrow("SELECT * FROM jarvis_proposals WHERE id = $1", pid)
    assert p["kind"] == "jarvis_live" and "ready to place real orders" in p["title"]
    assert "60 trades" in p["why"] and "$2 a trade" in p["why"]
    assert await book.propose_ready(pg_pool, bus) is None  # once, not every 10 minutes
    alerts = await bus.redis.xrange(f"{bus.prefix}{ALERTS}")
    assert any(b"jarvis.proposal" in v for _, f in alerts for v in f.values())

    # the owner turned it live (the API does the checks); the same tool now sends an intent
    await pg_pool.execute("UPDATE jarvis_book SET mode = 'live', live_risk_usd = 5")
    await products(pg_pool)
    await minutes(pg_pool, "BTCUSD", [50_000.0] * 5)
    c = T.Ctx(pg_pool, bus, None, settings=settings())
    _, out, ok = await T.run_tool(c, "take_trade", {
        "symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
        "setup": "key_level_bounce", "reason": "held 50k"})  # fmt: skip
    assert ok and out.startswith("LIVE order sent through Risk -> Execution"), out
    it = await pg_pool.fetchrow("SELECT * FROM order_intents WHERE origin = 'jarvis'")
    prm = jsonx.loads(it["params"])
    assert it["action"] == "place" and prm["kind"] == "market" and int(prm["size"]) == 10
    assert float(prm["bracket_stop_loss_price"]) == 49_500
    assert float(prm["bracket_take_profit_price"]) == 50_800
    t = await pg_pool.fetchrow(
        "SELECT * FROM bot_trades WHERE strategy = 'jarvis' AND mode = 'live'"
    )
    assert t["intent_id"] == it["id"] and t["runner_managed"] and float(t["risk_usd"]) == 5
    assert book._ctx(t["context"])["setup"] == "key_level_bounce"
    # one at a time, and never on a symbol with a position
    _, out, _ = await T.run_tool(c, "take_trade", {
        "symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800, "setup": "other",
        "reason": "x"})  # fmt: skip
    assert "already have an open BTCUSD" in out

    # filled at 50,010, then the bracket stop closes it at 49,500
    await pg_pool.execute(
        "UPDATE order_intents SET status = 'done', client_order_id = 'j1' WHERE id = $1", it["id"]
    )
    now = datetime.now(UTC)
    await pg_pool.execute(
        "INSERT INTO fills (fill_id, client_order_id, origin, symbol, side, size, price, ts)"
        " VALUES ('f1', 'j1', 'jarvis', 'BTCUSD', 'buy', 10, 50010, $1)", now)  # fmt: skip
    await pg_pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 10, 50010, '{}')"
    )
    assert await book.sync_live(pg_pool, bus) == []
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert float(t["entry"]) == 50_010 and t["filled_at"] is not None
    await pg_pool.execute("UPDATE positions SET size = 0 WHERE symbol = 'BTCUSD'")
    await pg_pool.execute(
        "INSERT INTO fills (fill_id, client_order_id, origin, symbol, side, size, price, ts)"
        " VALUES ('f2', 'sl1', 'external', 'BTCUSD', 'sell', 10, 49500, $1)",
        now + timedelta(minutes=5),
    )  # fmt: skip
    [done] = await book.sync_live(pg_pool, bus)
    assert done["result"] == "sl" and -1.2 < done["r"] < -1.0  # the fill slipped $10, fees
    rec = await book.record(pg_pool)
    assert rec["live"]["trades"] == 1 and rec["live"]["total_r"] < -1 and rec["mode"] == "live"

    # two more live losses: back to paper by itself
    for i in range(2):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, r_mult)"
            " VALUES ('live', 'jarvis', 'XAUTUSD', 'buy', 1, 4000, 3990, 4020, 5, $1,"
            " now() - interval '1 day', now() - interval '1 day' + $2 * interval '1 min',"
            " 'sl', -0.4)",
            f"l{i}", i + 1,
        )  # fmt: skip
    assert await book._demote_if_losing(pg_pool, bus) == "3 live losses in a row"
    st = await book.state(pg_pool)
    assert st["mode"] == "paper" and st["demote_reason"] == "3 live losses in a row"
    assert "Last put back to paper" in book.record_text(await book.record(pg_pool))


async def test_a_refused_live_entry_and_the_off_switch(pg_pool, bus):
    await products(pg_pool)
    await minutes(pg_pool, "XAUTUSD", [4000.0] * 5)
    await pg_pool.execute("UPDATE jarvis_book SET mode = 'live'")
    await pg_pool.execute(  # the owner holds gold: no live order on top of it
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('XAUTUSD', 5, 3990, '{}')"
    )
    args = {"symbol": "XAUTUSD", "side": "buy", "stop": 3980, "target": 4040,
            "setup": "other", "reason": "x"}  # fmt: skip
    c = T.Ctx(pg_pool, bus, None, settings=settings())
    assert "no live order: the symbol already has a position" in (
        await T.run_tool(c, "take_trade", args))[1]  # fmt: skip
    await pg_pool.execute("DELETE FROM positions")
    _, out, _ = await T.run_tool(c, "take_trade", args)
    assert out.startswith("LIVE order sent"), out
    await pg_pool.execute(
        "UPDATE order_intents SET status = 'rejected', reject_reason = 'max order size'"
        " WHERE origin = 'jarvis'"
    )
    [r] = await book.sync_live(pg_pool, bus)
    assert r["state"] == "refused"
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'jarvis'")
    assert t["result"] == "refused" and t["note"] == "max order size"
    await pg_pool.execute("UPDATE jarvis_book SET mode = 'off'")
    assert "turned your book off" in (await T.run_tool(c, "take_trade", args))[1]
