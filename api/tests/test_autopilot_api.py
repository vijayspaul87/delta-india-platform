"""Autopilot in the app: books per symbol, journal, playbook; book settings; going live."""

from engine.common import jsonx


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
        jsonx.dumps({"setup": "frvp", "setup_name": "FRVP POC", "signal_why": "POC held",
                      "session": "London"}).decode(),
        jsonx.dumps({"stop_method": "structure", "risk_pct": 0.5}).decode(),
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO autopilot_playbook (symbol, setup, state, trades, avg_r, reason)"
        " VALUES ('XAUTUSD', 'frvp', 'learning', 1, 2.48, '1 of 20 trades: still collecting')"
    )
    await bus.redis.lpush(
        f"{bus.prefix}autopilot:log:XAUTUSD",
        jsonx.dumps({"ts": 1, "text": "skipped Reversal: loses"}).decode(),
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
    assert (await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "demo"})).status_code == 422
    assert (await api.req("PUT", "/autopilot/ETHUSD", json={"mode": "off"})).status_code == 404
    assert (
        await pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'autopilot.book'") == 2
    )


async def test_going_live_needs_readiness_and_stepup(api, bus):
    await api.create_user()
    await api.login()
    pool = api.pool
    # not ready (no paper record): refused with the checks that failed
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "live"})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "not_ready"
    assert "closed trades" in r.json()["detail"]["detail"]
    # 60 paper trades that pass every readiness check
    for i in range(60):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd, r_mult)"
            " VALUES ('paper','autopilot','BTCUSD','buy',1,100,99,103,5,$1,"
            " now() - make_interval(hours => $2), now() - make_interval(hours => $2),"
            " 'tp', 10, $3)",
            f"p{i}",
            100 - i,
            2.0 if i % 2 else -1.0,
        )
    # ready, but real orders need the owner's code
    await api.expire_stepup()
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "live"})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    assert (
        await pool.fetchval("SELECT mode FROM autopilot_books WHERE symbol = 'BTCUSD'") == "paper"
    )
    await api.step_up()
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "live"})
    assert r.status_code == 200 and r.json()["changed"] == {"mode": "live"}
    btc = {b["symbol"]: b for b in (await api.c.get("/autopilot")).json()["books"]}["BTCUSD"]
    assert btc["mode"] == "live" and btc["live_record"]["trades"] == 0
    # while live, raising the risk needs the code again; lowering it or turning off does not
    await api.expire_stepup()
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"risk_usd": 50})
    assert r.status_code == 403
    assert (await api.req("PUT", "/autopilot/BTCUSD", json={"risk_usd": 2})).status_code == 200
    # resuming a paused LIVE book puts real orders back on: the code again
    await api.pool.execute(
        "UPDATE autopilot_books SET paused_until = now() + interval '1 h' WHERE symbol = 'BTCUSD'"
    )
    r = await api.req("PUT", "/autopilot/BTCUSD", json={"resume": True})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    assert (await api.req("PUT", "/autopilot/BTCUSD", json={"resume": True})).status_code == 200
    await api.expire_stepup()
    assert (await api.req("PUT", "/autopilot/BTCUSD", json={"mode": "off"})).status_code == 200


async def test_key_levels_and_history_replay_in_the_books(api, bus):
    await api.create_user()
    await api.login()
    pool = api.pool
    await pool.execute(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD', '1m', false, now(), 50000, 50010, 49990, 50000, 't')"
    )
    await pool.executemany(
        "INSERT INTO key_levels (symbol, price, lo, hi, touches, tests, held, broke, hold_rate,"
        " strong, first_ts, last_ts) VALUES ('BTCUSD', $1::numeric, $1::numeric - 40,"
        " $1::numeric + 40, $2, $3, $4, $5, $6,"
        " $7, 0, 0)",
        [(48800, 4, 4, 3, 1, 0.75, True), (49400, 2, 3, 0, 3, 0.0, False),
         (51000, 3, 0, 0, 0, None, True), (52500, 3, 2, 2, 0, 1.0, True)],
    )  # fmt: skip
    await pool.execute(
        "INSERT INTO autopilot_playbook (symbol, setup, state, reason, hist_trades, hist_avg_r,"
        " hist_days) VALUES ('BTCUSD', 'pullback', 'learning', 'collecting', 42, 0.31, 90)"
    )
    d = (await api.c.get("/autopilot")).json()
    btc = {b["symbol"]: b for b in d["books"]}["BTCUSD"]
    lv = btc["levels"]
    assert (lv["count"], lv["strong"]) == (4, 3) and lv["age_h"] is not None
    assert [x["price"] for x in lv["below"]] == [48800]  # the weak 49,400 is left out
    assert [x["price"] for x in lv["above"]] == [51000, 52500]
    assert lv["below"][0]["away_units"] == 1200.0 and lv["below"][0]["hold_rate"] == 0.75
    pb = {p["setup"]: p for p in d["playbook"]}["pullback"]
    assert pb["setup_name"] == "Trend pullback" and pb["hist_trades"] == 42
