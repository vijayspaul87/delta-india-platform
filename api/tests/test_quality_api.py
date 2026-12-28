"""GET /bot/quality: signed in only, read-only."""


async def test_quality(api):
    assert (await api.c.get("/bot/quality")).status_code == 401
    await api.create_user()
    await api.login()
    d = (await api.c.get("/bot/quality?days=7")).json()
    assert (await api.c.get("/stats/shadow?days=30")).json()["trades"] == 0
    assert d["days"] == 7 and d["trades"] == 0 and d["avg_r"] is None
    assert [m["strategy"] for m in d["members"]] == [
        "confluence_wide",
        "ob_zones_7m",
        "ob_bands",
        "conviction_4h",
        "conviction_calm",
    ]
    assert (await api.c.get("/bot/quality?days=0")).status_code == 422
