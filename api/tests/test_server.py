"""Server page data and the renewal date."""


async def test_server_status_and_info(api):
    await api.create_user()
    await api.login()
    r = await api.req("GET", "/server/status")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["disk"]["total_gb"] > 0 and j["database"]["bytes"] > 0
    assert j["database"]["tables"] and "used_bytes" in j["redis"]
    assert j["server"]["renewal_date"] is None and j["grafana"]["up"] is False
    assert any("Not reporting" in a["text"] for a in j["alarms"])  # no agents in tests
    r = await api.req(
        "PUT", "/server/info", json={"renewal_date": "2027-01-05", "provider": "Hostinger"}
    )
    assert r.status_code == 200
    j = (await api.req("GET", "/server/status")).json()
    assert j["server"]["renewal_date"] == "2027-01-05" and j["server"]["provider"] == "Hostinger"
    assert isinstance(j["server"]["days_left"], int)
