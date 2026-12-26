"""Claude's idea desk: signed in only; ask for a session, stop an idea."""


async def test_desk(api):
    assert (await api.c.get("/bot/desk")).status_code == 401
    assert (await api.c.post("/bot/desk/run")).status_code == 401
    await api.create_user()
    await api.login()
    old = (await api.c.get("/bot/old-years")).json()
    assert {"ob_bands", "ob_zones_7m"} <= {r["strategy"] for r in old["rows"]}
    d = (await api.c.get("/bot/desk")).json()
    assert d["ideas"] == [] and d["run"] is None and d["tested"] == 0
    assert (await api.req("POST", "/bot/desk/run")).status_code == 202
    assert (await api.req("POST", "/bot/desk/run")).status_code == 409
    assert (await api.c.get("/bot/desk")).json()["run"]["status"] == "queued"
    assert (await api.req("POST", "/bot/desk/5/stop")).status_code == 409
