"""The weekly review page's API: paper changes with an undo (paper settings only, no step-up) and
the live suggestions, which change nothing until approved through the Strategies route."""

import json
from datetime import UTC, datetime, timedelta

from engine.analysis import papertuner, tuneup
from engine.strategies.ta import Bar

LIVE = {"trail_atr": 10.0}
PAPER = {"trail_atr": 12.0}


async def both(pool):
    r = await pool.fetchrow("SELECT params, paper_params FROM strategies WHERE name = 'ob_bands'")
    return json.loads(r["params"]), json.loads(r["paper_params"])


async def test_weekly_review(api, monkeypatch):
    pool = api.pool
    now = datetime.now(UTC)

    async def history(pool, symbol, since, *, mark):
        t = int((now - timedelta(days=250)).timestamp())
        return [Bar(t, 1, 1, 1, 1, 1), Bar(int(now.timestamp()) - 60, 1, 1, 1, 1, 1)]

    def tuned(one_min, p, start):
        base = {"all": {"trades": 40, "avg_r": 0.2, "max_dd_pct": 4.0}, "first": 0.1,
                "second": 0.3}  # fmt: skip
        row = {"knob": "trail_atr", "from": p.trail_atr, "to": 8.0, "gain": 0.15, "ok": True,
               "trades": 42, "avg_r": 0.35, "first": 0.2, "second": 0.5,
               "max_dd_pct": 4.5}  # fmt: skip
        return {"base": base, "tried": [row], "best": row}

    monkeypatch.setattr(tuneup, "load_1m", history)

    async def older(pool, symbol, p, until, now):  # the same winner on older prices
        def run(q):
            a = round(1 - q.trail_atr / 20, 3)
            return {"all": {"trades": 50, "avg_r": a, "max_dd_pct": 4.0}, "first": a, "second": a}

        return run, 500

    monkeypatch.setattr(tuneup, "load_older", older)
    monkeypatch.setattr(tuneup, "tune", tuned)
    await pool.execute("UPDATE strategies SET state = 'research'")
    await pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false, params = $1::jsonb,"
        " paper_params = $2::jsonb WHERE name = 'ob_bands'",
        json.dumps(LIVE), json.dumps(PAPER),
    )  # fmt: skip
    assert (await api.c.get("/review/weekly")).status_code == 401
    assert (await api.req("POST", "/review/paper/1/undo")).status_code == 401
    await papertuner.daily(pool)
    text = await tuneup.weekly(pool)
    assert "**Paper settings changed this week:** 1." in text
    await api.create_user()
    await api.login()
    await api.expire_stepup()

    d = (await api.c.get("/review/weekly")).json()
    (c,) = d["changes"]
    assert (
        c["evidence"]["title"] == "OB bands (vj_bayes_ob): trailing stop (ATR) 12 -> 8"
        and c["can_undo"]
    )
    assert d["last_run"]["results"][0]["verdict"] == "changed"
    m = d["models"]  # the Claude models: shown, with no way to change them here
    assert len(m["tasks"]) == 6 and m["switches"] == [] and m["check"] is None
    (s,) = [x for x in d["suggestions"] if x["strategy"] == "ob_bands"]
    assert s["args"] == {"trail_atr": 8.0} and s["state"] == "paper"
    assert await both(pool) == (LIVE, {"trail_atr": 8.0})  # suggested, not applied

    # undo: the paper settings only, no code asked, once, audited
    r = await api.req("POST", f"/review/paper/{c['id']}/undo")
    assert r.status_code == 200, r.text
    assert await both(pool) == (LIVE, PAPER)
    r = await api.req("POST", f"/review/paper/{c['id']}/undo")
    assert r.status_code == 409 and "Already undone" in r.text
    assert (await api.req("POST", "/review/paper/999/undo")).status_code == 404
    assert await pool.fetchval(
        "SELECT count(*) FROM audit_log WHERE action = 'review.paper_undo'"
    ) == 1  # fmt: skip

    # the live settings: the Strategies route asks for the code, then changes params only
    r = await api.req("POST", f"/jarvis/proposals/{s['id']}/approve")
    assert r.status_code == 403 and await both(pool) == (LIVE, PAPER)
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{s['id']}/approve")
    assert r.status_code == 200, r.text
    assert await both(pool) == ({"trail_atr": 8.0}, PAPER)
    left = (await api.c.get("/review/weekly")).json()["suggestions"]
    assert s["id"] not in [x["id"] for x in left]


async def test_self_improvement_switch(api):
    assert (await api.c.get("/review/evolve")).status_code == 401
    await api.create_user()
    await api.login()
    r = (await api.c.get("/review/evolve")).json()
    assert r["on"] is False and len(r["bots"]) == 2 and r["history"] == []
    board = (await api.c.get("/review/scoreboard")).json()
    assert [b["ideas"] for b in board["bots"]] == [0, 0]
    before = await api.pool.fetch("SELECT name, state, params, paper_params FROM strategies")
    assert (await api.req("PUT", "/review/evolve", json={"enabled": True})).json()["on"] is True
    assert (await api.req("PUT", "/review/evolve", json={"enabled": True})).json()["on"] is True
    n = await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'review.evolve'")
    assert n == 1
    assert (await api.req("POST", "/review/evolve/9/undo")).status_code == 409
    assert (await api.req("PUT", "/review/evolve", json={"enabled": False})).json()["on"] is False
    # Jarvis's card does the same, only when approved
    from engine.analysis import evolve

    pid = await evolve.propose_on(api.pool, None, "enough paper trades now")
    assert (await api.req("POST", f"/jarvis/proposals/{pid}/approve")).status_code == 200
    assert (await api.c.get("/review/evolve")).json()["on"] is True
    after = await api.pool.fetch("SELECT name, state, params, paper_params FROM strategies")
    assert before == after  # no strategy setting, live or paper, is touched


async def test_strong_only_alerts_switch(api):
    assert (await api.c.get("/push/route")).status_code == 401
    await api.create_user()
    await api.login()
    r = (await api.c.get("/push/route")).json()
    assert r["strong_only"] is True and r["kept"] == [] and r["last_strong"] is None
    from engine.common import alertroute

    pid = await alertroute.propose_off(api.pool, None, "the owner wants every idea again")
    assert (await api.req("POST", f"/jarvis/proposals/{pid}/approve")).status_code == 200
    assert (await api.c.get("/push/route")).json()["strong_only"] is False
    for _ in range(2):
        r = await api.req("PUT", "/push/route", json={"strong_only": True})
        assert r.json()["strong_only"] is True
    n = await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'alerts.route'")
    assert n == 1
