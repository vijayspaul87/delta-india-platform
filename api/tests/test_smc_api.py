"""GET /market/smc and the Jarvis smc tool: the chart's SMC layer from stored 1m candles."""

from datetime import UTC, datetime, timedelta

from engine.jarvis import tools as T
from engine.tests.unit.test_smc import _story


async def _store(pool, symbol: str, story, end: datetime) -> None:
    """Each 15m bar of the story as 15 one-minute candles (open, high, low, then the close),
    ending just before `end`, plus one forming 1m candle that must be ignored."""
    start = end - timedelta(minutes=15 * len(story) + 1)
    start = start.replace(second=0, microsecond=0)
    start -= timedelta(minutes=start.minute % 15)
    rows = []
    for i, (o, h, low, c) in enumerate(story):
        t0 = start + timedelta(minutes=15 * i)
        for k in range(15):
            px = [o, h, low][k] if k < 3 else c
            rows.append((symbol, "1m", t0 + timedelta(minutes=k), px, px if k != 1 else h,
                         px if k != 2 else low, px))  # fmt: skip
    rows.append((symbol, "1m", start + timedelta(minutes=15 * len(story)), 1, 1, 1, 1))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ($1, $2, $3, $4, $5, $6, $7, 0, false, 't')",
        rows,
    )


async def test_smc_route_and_jarvis_tool(api):
    await api.create_user()
    await api.login()
    await _store(api.pool, "BTCUSD", _story(), datetime.now(UTC))
    r = await api.req("GET", "/market/smc?symbol=btcusd&minutes=15&days=2")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["symbol"] == "BTCUSD" and d["minutes"] == 15 and d["trend"] == "up"
    assert [s["side"] for s in d["signals"]] == ["buy"]
    assert d["signals"][0]["entry"] == 103.2 and d["price"] == 104.9  # the forming 1m ignored
    assert any(e["kind"] == "CHoCH" for e in d["events"])
    # bad input
    assert (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=500")).status_code == 422
    # no candles: an empty read, not an error
    e = (await api.req("GET", "/market/smc?symbol=XAUTUSD&minutes=15")).json()
    assert e["signals"] == [] and e["note"] == "not enough candles yet"
    # Jarvis reads the same
    c = T.Ctx(api.pool, None, None)
    tier, text, ok = await T.run_tool(c, "smc", {"symbol": "BTCUSD", "minutes": 15, "days": 2})
    assert ok and tier == "read"
    assert "structure up" in text and "latest signal BUY at 103.2" in text
    _, text, _ = await T.run_tool(c, "smc", {"symbol": "XAUTUSD"})
    assert "No smart money read" in text or "not enough" in text


async def test_smc_signals_paper_traded_with_their_record(api):
    """A fresh SMC signal becomes a paper trade of smc_15m (once, also after a restart); the
    chart and Jarvis see the newest backtest verdict and the paper record beside the signal."""
    from engine.agents.setups import SetupsAgent
    from engine.common import jsonx

    await api.create_user()
    await api.login()
    pool = api.pool
    # paused by default since migration 0074: the owner turned it back on
    await pool.execute("UPDATE strategies SET paused = false WHERE name = 'smc_15m'")
    await _store(pool, "BTCUSD", _story(), datetime.now(UTC))
    d = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=15&days=2")).json()
    sig = d["signals"][0]
    assert d["record"] == {"minutes": 15, "tested": True, "lab": None,
                           "paper": {"strategy": "smc_15m", "closed": 0, "open": 0, "wins": 0,
                                     "avg_r": None}}  # fmt: skip
    bus = api.app.state.core.bus
    agent = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    now = sig["close_time"] + 120
    assert await agent.smc_paper(now) == 1
    t = await pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'smc_15m'")
    assert t["mode"] == "paper" and t["side"] == "buy" and float(t["entry"]) == 103.2
    assert t["setup_id"] == f"smc_15m:BTCUSD:{sig['time']}"
    assert await agent.smc_paper(now + 5) == 0  # same candle: not looked at again
    again = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    assert await again.smc_paper(now) == 0  # after a restart: the same signal once
    # the bar that just closed is not stored yet (the 1m candles lag): the pass is repeated
    # instead of taking the signal a whole bar late; after BAR_WAIT_S it stops waiting
    from engine.agents.setups import bar_seen

    wait = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    ahead = (d["last_bar"] // 900 + 3) * 900
    assert await wait.smc_paper(ahead + 5) == 0 and 15 not in wait._smc_bucket
    assert await wait.smc_paper(ahead + 400) == 0 and wait._smc_bucket[15] == ahead
    assert bar_seen({"last_bar": 900}, 1800, 15, 1805) and bar_seen(
        {"last_bar": None}, 1800, 15, 1805
    )
    assert not bar_seen({"last_bar": 0}, 1800, 15, 1805) and bar_seen(
        {"last_bar": 0}, 1800, 15, 2101
    )
    # too old: not taken
    late = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    await pool.execute("DELETE FROM bot_trades")
    assert await late.smc_paper(sig["close_time"] + 3 * 900) == 0
    # switched off on the Ideas screen: not traded
    await pool.execute("UPDATE strategies SET paused = true WHERE name = 'smc_15m'")
    assert await SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"],
                             ob_minutes=7).smc_paper(now) == 0  # fmt: skip
    await pool.execute("UPDATE strategies SET paused = false WHERE name = 'smc_15m'")
    assert await SetupsAgent(pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"],
                             ob_minutes=7).smc_paper(now) == 1  # fmt: skip
    # listed with its switch on the Ideas screen
    ideas = (await api.req("GET", "/bot/ideas")).json()
    assert ideas["strategies"]["smc_15m"] == {"state": "paper", "paused": False}
    assert ideas["strategies"]["smc_60m"]["state"] == "paper"
    # the newest finished backtest run's row, beside the paper record
    row = {"strategy": "smc_15m", "label": "x", "symbol": "BTCUSD", "trades": 2482,
           "avg_r": -0.398, "win_rate": 22.0, "pf": 0.48, "verdict": "losing"}  # fmt: skip
    nodata = {"strategy": "smc_60m", "label": "x", "symbol": "BTCUSD", "trades": 0,
              "avg_r": None, "win_rate": None, "pf": None, "verdict": "no data"}  # fmt: skip
    club = {**row, "strategy": "club_pullback", "trades": 53, "avg_r": 0.31,
            "verdict": "promising"}  # fmt: skip
    rid = await pool.fetchval(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols, status, rows,"
        " finished_at) VALUES ('t', 'delta', 730, '{BTCUSD}', 'done', $1::jsonb, now())"
        " RETURNING id",
        jsonx.dumps([row, nodata, club]).decode(),
    )
    rec = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=15&days=2")).json()["record"]
    assert rec["lab"]["run"] == rid and rec["lab"]["verdict"] == "losing"
    assert rec["lab"]["trades"] == 2482 and rec["paper"]["open"] == 1
    five = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=5&days=2")).json()["record"]
    assert five["tested"] is False and five["lab"] is None and five["paper"] is None
    # Jarvis reads the same before it suggests a signal
    c = T.Ctx(pool, None, None)
    _, text, _ = await T.run_tool(c, "smc", {"symbol": "BTCUSD", "minutes": 15, "days": 2})
    assert f"Backtest (run #{rid}): 15m signals losing, -0.40R per trade" in text
    assert "Paper: no closed trades yet." in text
    # a "no data" row of a run is not a result
    hour = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=60&days=2")).json()["record"]
    assert hour["tested"] and hour["lab"] is None
    # the clubbed strategy: where its two inputs stand, with its lab row and paper record
    tier, text, ok = await T.run_tool(c, "club", {"symbol": "BTCUSD"})
    assert ok and tier == "read" and "BTCUSD: no club read" in text  # too few candles here
    assert f"Backtest (run #{rid}): promising, +0.31R per trade over 53 trades" in text
    assert text.endswith("Paper: no closed trades yet.")
