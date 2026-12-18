"""Deploy button API: reads deploy_state, inserts one request at a time, step-up + DEPLOY."""

import pytest

from engine.common import jsonx

A, B, C = "a" * 40, "b" * 40, "c" * 40


async def set_state(pool, *, ci="success", require_ci=True, age="0 seconds"):
    await pool.execute(
        "INSERT INTO deploy_state (id, head, origin_main, pending, recent, require_ci, checked_at)"
        " VALUES (1, $1, $2, $3::jsonb, $4::jsonb, $5, now() - $6::text::interval)"
        " ON CONFLICT (id) DO UPDATE SET pending = EXCLUDED.pending,"
        " require_ci = EXCLUDED.require_ci, checked_at = EXCLUDED.checked_at",
        B,
        C,
        jsonx.dumps([{"sha": C, "subject": "new", "ci": ci}]).decode(),
        jsonx.dumps([{"sha": B, "subject": "now"}, {"sha": A, "subject": "old"}]).decode(),
        require_ci,
        age,
    )


@pytest.fixture
async def ready(api):
    await api.create_user()
    await api.login()
    return api


async def test_status_before_deployer_reports(ready):
    r = await ready.req("GET", "/deploy")
    assert r.status_code == 200
    assert r.json() == {"state": None, "requests": [], "open_positions": 0}


async def test_deploy_flow(ready):
    api = ready
    await set_state(api.pool)
    body = {"target": C, "confirm": "DEPLOY", "when_flat": True}
    await api.expire_stepup()
    r = await api.req("POST", "/deploy", json={**body, "confirm": "deploy"})
    assert r.status_code == 400
    r = await api.req("POST", "/deploy", json=body)
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("POST", "/deploy", json=body)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    r = await api.req("POST", "/deploy", json=body)
    assert r.status_code == 409 and r.json()["detail"]["error"] == "busy"
    s = (await api.req("GET", "/deploy")).json()
    assert s["state"]["deployer_alive"] and s["state"]["pending"][0]["sha"] == C
    assert s["requests"][0]["status"] == "pending" and s["requests"][0]["when_flat"]
    assert await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action='deploy.deploy'")
    r = await api.req("POST", f"/deploy/{rid}/cancel")
    assert r.status_code == 200
    r = await api.req("POST", f"/deploy/{rid}/cancel")
    assert r.status_code == 409
    # roll back to an earlier commit; not to the running one
    r = await api.req(
        "POST", "/deploy", json={"kind": "rollback", "target": B, "confirm": "DEPLOY"}
    )
    assert r.status_code == 409
    r = await api.req(
        "POST", "/deploy", json={"kind": "rollback", "target": A, "confirm": "DEPLOY"}
    )
    assert r.status_code == 200


async def test_refusals(ready):
    api = ready
    await api.step_up()
    body = {"target": C, "confirm": "DEPLOY"}
    r = await api.req("POST", "/deploy", json=body)
    assert r.json()["detail"]["error"] == "deployer_offline"
    await set_state(api.pool, age="10 minutes")
    assert (await api.req("POST", "/deploy", json=body)).json()["detail"][
        "error"
    ] == "deployer_offline"
    await set_state(api.pool, ci="failure")
    assert (await api.req("POST", "/deploy", json=body)).json()["detail"]["error"] == "ci_not_green"
    await set_state(api.pool, ci="failure", require_ci=False)
    assert (await api.req("POST", "/deploy", json=body)).status_code == 200
    r = await api.req("POST", "/deploy", json={"target": "d" * 40, "confirm": "DEPLOY"})
    assert r.status_code == 409
    r = await api.req("POST", "/deploy", json={"target": "main", "confirm": "DEPLOY"})
    assert r.status_code in (400, 422)
