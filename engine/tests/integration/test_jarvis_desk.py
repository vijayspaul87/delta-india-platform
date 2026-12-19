"""The desk on a real database: daily closes from stored candles, Delta funding normalised to
8 h, the circuit breaker on the journal with the book's own cap, the pre-trade gate (no stop,
revenge risk), the coach's evidence, and the playbook tool."""

from datetime import UTC, datetime, timedelta

from engine.jarvis import desk
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import books


async def candles(pool, sym, days, start=50_000.0, step=0.002, mark=False):
    t0 = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(days=days)
    rows = []
    for d in range(days):
        for h in (0, 12):
            px = start * (1 + step) ** d
            rows.append((sym, "1h", t0 + timedelta(days=d, hours=h), px, px, px, px, mark))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, is_mark, volume,"
        " source) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,1,'test') ON CONFLICT DO NOTHING",
        rows,
    )


async def trade(pool, r, minutes_ago, *, symbol="BTCUSD", setup="pullback", risk=5,
                mfe=None, opened_minutes=None):  # fmt: skip
    closed = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    opened = closed - timedelta(minutes=opened_minutes or 60)
    await pool.execute(
        "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit,"
        " risk_usd, setup_id, opened_at, closed_at, result, r_mult, mfe_r, strategy, context)"
        " VALUES ('paper', $1, 'buy', 1, 100, 99, 102, $2, $3, $4, $5, 'closed', $6, $7,"
        " 'autopilot', jsonb_build_object('setup', $8::text, 'session', 'asia'))",
        symbol, risk, f"s{minutes_ago}{r}", opened, closed, r, mfe, setup,
    )  # fmt: skip


async def test_regime_from_stored_candles_and_funding(pg_pool):
    await candles(pg_pool, "BTCUSD", 260)
    closes = await desk.daily_closes(pg_pool, "BTCUSD")
    assert len(closes) >= 259 and closes[-1] > closes[0]
    await pg_pool.execute(
        "INSERT INTO funding_rates (ts, symbol, rate, interval_s) VALUES"
        " (now() - interval '1 hour', 'BTCUSD', 0.0125, 3600)"
    )  # 0.0125% an hour = 0.1% per 8 h: euphoric
    assert abs(await desk.funding_8h(pg_pool, "BTCUSD") - 0.1) < 1e-9
    r = await desk.regime(pg_pool, "BTCUSD")
    by = {p.name: p for p in r.parts}
    assert by["trend"].score == 100 and by["funding"].score == 10 and r.zone != "UNKNOWN"
    gold = await desk.regime(pg_pool, "XAUTUSD")
    assert gold.zone == "UNKNOWN" and gold.days == 0
    # a recently listed contract: 30 traded days, 240 days of mark price -> the mark wins
    await candles(pg_pool, "XAUTUSD", 30, start=4000)
    assert len(await desk.daily_closes(pg_pool, "XAUTUSD")) <= 31
    await candles(pg_pool, "XAUTUSD", 240, start=3000, step=0, mark=True)
    closes = await desk.daily_closes(pg_pool, "XAUTUSD")
    assert len(closes) >= 239 and set(closes) == {3000.0}  # the mark series alone, not mixed
    assert (await desk.regime(pg_pool, "XAUTUSD")).zone != "UNKNOWN"


async def test_circuit_gate_coach_and_playbook(pg_pool, bus):
    await books(pg_pool)
    await pg_pool.execute("UPDATE autopilot_books SET daily_loss_r = 2 WHERE symbol = 'BTCUSD'")
    await trade(pg_pool, 1.8, 2900, setup="breakout", mfe=2.0)  # two days ago
    await trade(pg_pool, -1.0, 200, mfe=1.6)
    await trade(pg_pool, -1.3, 20, risk=8, opened_minutes=170)  # opened 10 min after the -1R
    cb = await desk.circuit(pg_pool, strategy="autopilot", symbol="BTCUSD")
    if datetime.now(UTC).hour >= 4:  # both losses closed today (UTC): -2.3R
        assert cb.state == "HALTED" and cb.rules[0]["rule"] == "daily_loss"
    assert cb.streak == 2 and "autopilot BTCUSD" in cb.scope

    g = await desk.gate(pg_pool, "BTCUSD", "buy", 50_000, None, 5)
    checks = {c["check"]: c["result"] for c in g.checks}
    assert g.decision == "NO_GO" and checks["stop"] == "block" and checks["revenge"] == "block"
    g = await desk.gate(pg_pool, "BTCUSD", "buy", 50_000, 49_500, 30,
                        now=datetime.now(UTC) + timedelta(days=2))  # fmt: skip
    checks = {c["check"]: c["result"] for c in g.checks}
    assert checks["stop"] == "pass" and checks["size"] == "review" and checks["revenge"] == "pass"

    c = T.Ctx(pg_pool, bus, None)
    _, out, ok = await T.run_tool(c, "coach", {"days": 7})
    assert ok and "3 trades" in out and "revenge-risk entries" in out
    assert "winners given back" in out and "losses past the stop" in out and "size creep" in out
    _, out, ok = await T.run_tool(c, "pre_trade_check", {"symbol": "BTCUSD", "side": "buy",
                                                         "entry": 50000})  # fmt: skip
    assert ok and out.startswith("Pre-trade check: NO_GO") and "not an order" in out
    _, out, ok = await T.run_tool(c, "playbook", {"name": "scenario"})
    assert ok and "Base" in out and "claude-trading-skills" in out
    _, out, _ = await T.run_tool(c, "playbook", {"name": "../../etc/passwd"})
    assert out.startswith("Unknown playbook")
    _, out, ok = await T.run_tool(c, "autopilot", {})
    assert ok and "Results (closed trades: today; last 7 days):" in out
    assert "BTCUSD paper:" in out and "7 days 3 trades -0.50R, 1 won" in out
    _, out, ok = await T.run_tool(c, "circuit_breaker", {})
    assert ok and "autopilot BTCUSD" in out and "autopilot XAUTUSD" in out


async def test_why_no_trades_gathers_what_decides_entries(pg_pool, bus):
    from engine.common import jsonx

    await books(pg_pool)
    now = datetime.now(UTC)
    await pg_pool.execute(
        "INSERT INTO entry_blocks (ts, strategy, mode, symbol, side, guard, reason, entry,"
        " stop_loss, take_profit) VALUES ($1, 'ob_zones_7m', 'paper', 'BTCUSD', 'sell',"
        " 'bounce filter', 'bounce filter: up 1,900 from the 44,500 low', 45000, 45300, 44400)",
        now - timedelta(hours=1),
    )
    await pg_pool.execute(
        "INSERT INTO strategy_events (name, kind, detail) VALUES"
        " ('mtf_trend', 'signal', '{}'), ('mtf_trend', 'skip', '{\"why\": \"kill switch is on\"}')"
    )
    note = {"ts": now.timestamp() - 60, "text": "skipped Retest SELL: lab verdict"}
    await bus.redis.lpush(f"{bus.prefix}autopilot:log:BTCUSD", jsonx.dumps(note).decode())
    c = T.Ctx(pg_pool, bus, None)
    _, out, ok = await T.run_tool(c, "why_no_trades", {"symbol": "BTCUSD", "hours": 24})
    assert ok, out
    assert "Kill switch: off" in out and "Trades opened: none" in out
    assert "- bounce filter x1; latest: bounce filter: up 1,900" in out
    assert "skipped Retest SELL: lab verdict" in out
    assert "Autopilot book: paper" in out or "Autopilot book: off" in out
