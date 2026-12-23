"""Settings -> Claude plan API: one sign-in at a time, step-up to start and to send the code,
the link shown only while waiting for the code, the code never audited, cancel, and the
connected date (and when to reconnect) once the deployer finished it."""

import pytest


@pytest.fixture
async def ready(api):
    await api.create_user()
    await api.login()
    return api


async def test_connect_flow(ready):
    api = ready
    s = (await api.req("GET", "/claude-plan")).json()
    assert s["request"] is None and s["connected_at"] is None and not s["deployer_alive"]
    assert s["backend"].startswith(("API key", "off"))
    await api.expire_stepup()
    r = await api.req("POST", "/claude-plan/connect")
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("POST", "/claude-plan/connect")
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert (await api.req("POST", "/claude-plan/connect")).status_code == 409  # one at a time
    # no code before the server has a link
    r = await api.req("POST", f"/claude-plan/{rid}/code", json={"code": "abc123#def456"})
    assert r.status_code == 409
    # the deployer started the sign-in and put the link in
    link = "https://claude.ai/oauth/authorize?xyz123"
    await api.pool.execute(
        "UPDATE claude_connect SET status = 'link', url = $2 WHERE id = $1", rid, link
    )
    s = (await api.req("GET", "/claude-plan")).json()
    assert s["request"]["status"] == "link" and s["request"]["url"] == link
    assert s["deployer_alive"]  # busy running the sign-in, not gone
    r = await api.req("POST", f"/claude-plan/{rid}/code", json={"code": "bad code!"})
    assert r.status_code == 422
    r = await api.req("POST", f"/claude-plan/{rid}/code", json={"code": " abc123#def456 "})
    assert r.status_code == 200
    row = await api.pool.fetchrow("SELECT status, code FROM claude_connect WHERE id = $1", rid)
    assert (row["status"], row["code"]) == ("code", "abc123#def456")
    s = (await api.req("GET", "/claude-plan")).json()
    assert s["request"]["url"] is None  # the link only while it is needed
    audit = await api.pool.fetch("SELECT action, details::text AS d FROM audit_log")
    assert {"claude_plan.connect", "claude_plan.code"} <= {a["action"] for a in audit}
    assert all("abc123" not in (a["d"] or "") for a in audit)
    # the deployer finished it
    await api.pool.execute(
        "UPDATE claude_connect SET status = 'done', code = NULL, finished_at = now() WHERE id = $1",
        rid,
    )
    s = (await api.req("GET", "/claude-plan")).json()
    assert s["connected_at"] and s["renew_by"] > s["connected_at"]
    assert s["request"]["status"] == "done"


async def test_cancel_and_a_dead_sign_in(ready):
    api = ready
    await api.step_up()
    rid = (await api.req("POST", "/claude-plan/connect")).json()["id"]
    assert (await api.req("POST", f"/claude-plan/{rid}/cancel")).status_code == 200
    assert (await api.req("POST", f"/claude-plan/{rid}/cancel")).status_code == 409
    rid = (await api.req("POST", "/claude-plan/connect")).json()["id"]
    await api.pool.execute(
        "UPDATE claude_connect SET updated_at = now() - interval '20 minutes' WHERE id = $1", rid
    )
    r = await api.req("POST", "/claude-plan/connect")  # the dead one does not block
    assert r.status_code == 200
    st = await api.pool.fetchval("SELECT status FROM claude_connect WHERE id = $1", rid)
    assert st == "failed"
