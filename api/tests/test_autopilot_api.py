"""Autopilot in the app: books per symbol, journal, playbook; book settings (paper only)."""

import orjson


async def test_books_journal_playbook_and_settings(api, bus):
    await api.create_user()
    await api.login()
    pool = api.pool
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd, r_mult,"
        " exit_reason, note, mfe_r, mae_r, context, plan, lesson) VALUES ('paper','autopilot',"
        " 'XAUTUSD','buy',250,4000,3980,4050,5,'autopilot:XAUTUSD:1',now(),now(),'tp',12.4,2.48,"
        " 'tp','take-profit hit',2.5,0.3,$1::jsonb,$2::jsonb,'Worked: FRVP POC ran to the target')",
        orjson.dumps({"setup": "frvp", "setup_name": "FRVP POC", "signal_why": "POC held",
                      "session": "London"}).decode(),
        orjson.dumps({"stop_method": "structure", "risk_pct": 0.5}).decode(),
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO autopilot_playbook (symbol, setup, state, trades, avg_r, reason)"
        " VALUES ('XAUTUSD', 'frvp', 'learning', 1, 2.48, '1 of 20 trades: still collecting')"
    )
    await bus.redis.lpush(
        f"{bus.prefix}autopilot:log:XAUTUSD",
        orjson.dumps({"ts": 1, "text": "skipped Reversal: loses"}).decode(),
    )
    d = (await api.c.get("/autopilot")).json()
    books = {b["symbol"]: b for b in d["books"]}
    assert set(books) == {"BTCUSD", "XAUTUSD"}
    gold = books["XAUTUSD"]
    assert gold["mode"] == "paper" and gold["record"]["trades"] == 1
    assert gold["exits"]["tp_r"] == 2.5 and gold["stop_band_pct"] == [0.1, 0.8]
    assert gold["ready"]["ready"] is False and gold["log"][0]["text"].startswith("skipped")
    assert books["BTCUSD"]["exits"]["tp_r"] == 3.0
    [j] = d["journal"]
    assert j["setup_name"] == "FRVP POC" and j["exit_text"] == "take-profit hit"
    assert j["lesson"] == "Worked: FRVP POC ran to the target"
    assert j["plan"]["stop_method"] == "structure" and float(j["r"]) == 2.48
    assert (j["unit"], j["sl_units"], j["tp_units"]) == ("pips", 2000.0, 5000.0)
    assert gold["unit"] == "pips" and books["BTCUSD"]["unit"] == "points"
    assert d["playbook"][0]["setup_name"] == "FRVP POC"

    r = await api.req("PUT", "/autopilot/XAUTUSD", json={"mode": "off", "risk_usd": 3})
    assert r.status_code == 200 and r.json()["changed"] == {"mode": "off", "risk_usd": "3"}
    assert await pool.fetchval("SELECT mode FROM autopilot_books WHERE symbol = 'XAUTUSD'") == "off"
    await pool.execute("UPDATE autopilot_books SET paused_until = now() + interval '1 h'")
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"resume": True})
    assert r.json()["changed"] == {"resume": True}
    assert (
        await pool.fetchval("SELECT paused_until FROM autopilot_books WHERE symbol = 'BTCUSD'")
        is None
    )
    assert (await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "live"})).status_code == 422
    assert (await api.req("PUT", "/autopilot/ETHUSD", json={"mode": "off"})).status_code == 404
    assert (
        await pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'autopilot.book'") == 2
    )
