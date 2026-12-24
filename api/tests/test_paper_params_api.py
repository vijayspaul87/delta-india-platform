"""PUT /strategies/{name}/paper-params: the paper settings only, checked like the live ones."""

import json

from engine.common import jsonx


async def both(pool):
    r = await pool.fetchrow("SELECT params, paper_params FROM strategies WHERE name = 'mtf_trend'")
    return jsonx.loads(r["params"]), jsonx.loads(r["paper_params"])


async def test_paper_params(api, monkeypatch):
    from api.routes import trading

    pool, url = api.pool, "/strategies/mtf_trend/paper-params"
    live = {"trail_atr": 10.0}
    await pool.execute(
        "UPDATE strategies SET state = 'paper', paused = true, params = $1::jsonb,"
        " paper_params = '{}'::jsonb, paper_updated_at = now() - interval '9 days'"
        " WHERE name = 'mtf_trend'",
        json.dumps(live),
    )
    body = {"params": {"trail_atr": 8.0}}
    assert (await api.req("PUT", url, json=body)).status_code == 401
    await api.create_user()
    await api.login()
    await api.expire_stepup()
    (s,) = [x for x in (await api.c.get("/strategies")).json() if x["name"] == "mtf_trend"]
    assert s["params"] == s["paper_params"] == live  # none of its own yet: the live ones

    # paper sends testnet orders here: confirmed like before
    monkeypatch.setattr(trading, "_sends_orders", lambda state: True)
    assert (await api.req("PUT", url, json=body)).status_code == 403
    # simulated (a live server): no code needed
    monkeypatch.setattr(trading, "_sends_orders", lambda state: state != "paper")
    r = await api.req("PUT", url, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["params"], r.json()["paper_params"]) == (live, {"trail_atr": 8.0})
    assert await both(pool) == (live, {"trail_atr": 8.0})
    fresh = "SELECT paper_updated_at > now() - interval '1 minute' FROM strategies WHERE name = $1"
    assert await pool.fetchval(fresh, "mtf_trend")  # the proof for a copy to live starts again

    for bad in ({"trail_atr": 999}, {"nope": 1}):
        assert (await api.req("PUT", url, json={"params": bad})).status_code == 422
    r = await api.req("PUT", "/strategies/not_there/paper-params", json=body)
    assert r.status_code == 404
    assert await both(pool) == (live, {"trail_atr": 8.0})
