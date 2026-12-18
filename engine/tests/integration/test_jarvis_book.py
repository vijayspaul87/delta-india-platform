"""Jarvis's paper book on a real database: a paper trade opens at the last price, sized to the
book's risk, with its reasons; the guards refuse a second open trade, a bad stop, the daily cap
and a halted circuit breaker; the paper bot closes it at the stop and records R; the record
and readiness come from those trades; second opinions are graded against how trades ended.
Nothing here can reach an order path: the book only writes bot_trades rows (mode 'paper')."""

from datetime import UTC, datetime, timedelta

from engine.agents.setups.bot import Bot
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
    no = await T.run_tool(c0, "paper_trade", plan)
    assert "no contract details for BTCUSD" in no[1]
    await products(pg_pool)
    c = T.Ctx(pg_pool, bus, None, settings=settings())
    _, out, ok = await T.run_tool(c, "paper_trade", {
        "symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
        "setup": "key_level_bounce", "reason": "held the 50k level twice"})  # fmt: skip
    assert ok and out.startswith("PAPER trade #") and "1.6R" in out and "never real money" in out
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'jarvis'")
    assert t["mode"] == "paper" and t["size"] == 10 and float(t["risk_usd"]) == 5.0
    ctx = book._ctx(t["context"])
    assert ctx["setup"] == "key_level_bounce" and ctx["rr"] == 1.6 and ctx["reason"]

    async def refused(**kw):
        args = {"symbol": "BTCUSD", "side": "buy", "stop": 49_500, "target": 50_800,
                "setup": "other", "reason": "x", **kw}  # fmt: skip
        return (await T.run_tool(c, "paper_trade", args))[1]

    assert "already have an open BTCUSD" in await refused()
    await pg_pool.execute("UPDATE bot_trades SET closed_at = now() WHERE id = $1", t["id"])
    assert "stop must be below" in await refused(stop=50_100)
    assert "need at least 1.2R" in await refused(target=50_300)
    assert "keep it 0.1-5" in await refused(stop=49_990, target=50_100)
    assert "the cap is 1" in (await T.run_tool(T.Ctx(pg_pool, bus, None,
        settings=settings(jarvis_paper_max_day=1)), "paper_trade", {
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
            f"x{i}", now - timedelta(hours=3 - i),
        )  # fmt: skip
    s = settings()
    try:
        await book.open_trade(pg_pool, bus, s, symbol="XAUTUSD", side="buy", stop=3990,
                              target=4020, setup="other", reason="x")  # fmt: skip
        raise AssertionError("should be refused")
    except book.Refused as e:
        assert "circuit breaker says HALTED" in str(e) and "losing_streak" in str(e)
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
