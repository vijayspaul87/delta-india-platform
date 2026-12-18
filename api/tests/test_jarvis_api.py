"""Jarvis in the app: the page's state, the live feed (only newer steps), a task with its steps,
asking (audited, deep model, budget, off without a key), steer / write it up now / cancel."""

import pytest

from engine.jarvis import engine as E


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={
            "anthropic_api_key": "test-key",
            "jarvis_daily_usd": 1.0,
            "mattermost_command_token": "tok9",
        }
    )


async def test_page_feed_ask_steer_finish_cancel(api):
    await api.create_user()
    await api.login()
    pool = api.pool
    await pool.execute(
        "INSERT INTO autopilot_books (symbol) VALUES ('BTCUSD'), ('XAUTUSD') ON CONFLICT DO NOTHING"
    )
    t = await E.create_task(pool, origin="event", trigger_kind="loss_streak", title="Losing streak",
                            prompt="p", model="claude-opus-5-5")  # fmt: skip
    await E.step(pool, t, "act", "pause_autopilot(BTCUSD) -> paused", {"tier": "safe"}, 0.01)
    await pool.execute(
        "INSERT INTO jarvis_memory (kind, symbol, text) VALUES ('pattern', 'BTCUSD', 'x')"
    )
    d = (await api.c.get("/jarvis")).json()
    assert d["on"] and not d["running"] and d["budget"] == {"spent": 0.0, "limit": 1.0}
    assert d["today"] == {"thoughts": 1, "asked": 0, "actions": 1}
    assert d["tasks"][0]["title"] == "Losing streak" and d["memory"]["counts"] == {"pattern": 1}
    assert [m["symbol"] for m in d["market"]] == ["BTCUSD", "XAUTUSD"]
    assert {x["tier"] for x in d["tools"]} == {"read", "safe"} and d["kill"] is False

    feed = (await api.c.get("/jarvis/steps")).json()
    assert [s["kind"] for s in feed["items"]] == ["trigger", "act"]
    assert (await api.c.get(f"/jarvis/steps?after={feed['last']}")).json()["items"] == []
    full = (await api.c.get(f"/jarvis/tasks/{t}")).json()
    assert full["prompt"] == "p" and len(full["steps"]) == 2

    r = await api.req("POST", "/jarvis/ask", json={"text": "How did gold do today?"})
    assert r.status_code == 200
    q = r.json()["id"]
    row = await pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", q)
    assert row["origin"] == "owner" and row["model"] == "claude-opus-5-5"
    assert "<question>" in row["prompt"] and row["created_by"] == "user:vijay"
    assert await pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'jarvis.ask'") == 1

    assert (
        await api.req("POST", f"/jarvis/tasks/{q}/steer", json={"text": "only gold"})
    ).status_code == 200
    await api.req("POST", f"/jarvis/tasks/{q}/steer", json={"text": "and briefly"})
    assert await pool.fetchval("SELECT steer FROM jarvis_tasks WHERE id = $1", q) == (
        "only gold / and briefly"
    )
    assert (await api.req("POST", f"/jarvis/tasks/{q}/finish")).json()["finish"] is True
    assert (await api.req("POST", f"/jarvis/tasks/{q}/cancel")).json()["status"] == "cancelled"
    assert (await api.req("POST", f"/jarvis/tasks/{q}/cancel")).status_code == 409
    assert (await api.c.get("/jarvis/tasks/999")).status_code == 404

    await pool.execute("UPDATE jarvis_tasks SET cost_usd = 2")
    r = await api.req("POST", "/jarvis/ask", json={"text": "again?"})
    assert r.status_code == 429 and r.json()["detail"]["error"] == "budget"


async def test_ask_refused_when_jarvis_is_off(api):
    await api.create_user()
    await api.login()
    api.app.state.core.settings = api.app.state.core.settings.model_copy(
        update={"anthropic_api_key": ""}
    )
    r = await api.req("POST", "/jarvis/ask", json={"text": "hello there"})
    assert r.status_code == 503 and r.json()["detail"]["error"] == "jarvis_off"


async def test_memory_evidence_schedule_and_mattermost_jarvis(api):
    await api.create_user()
    await api.login()
    await api.pool.execute(
        "INSERT INTO jarvis_memory (kind, symbol, text, check_spec, samples, agree, confidence)"
        " VALUES ('rule', 'BTCUSD', 'Asia sells lose',"
        ' \'{"expect": "loses", "side": "sell", "symbol": "BTCUSD"}\', 22, 19, 0.83),'
        " ('note', NULL, 'plain note', NULL, 0, 0, 0.5)"
    )
    d = (await api.c.get("/jarvis")).json()
    assert d["schedule"] == {"plan_utc": "03:00", "report_utc": "18:00",
                             "promote": {"confidence": 0.7, "trades": 20}}  # fmt: skip
    top, note = d["memory"]["latest"][0], d["memory"]["latest"][1]
    assert top["check"] == "autopilot BTCUSD sells lose" and (top["samples"], top["agree"]) == (
        22,
        19,
    )
    assert note["check"] is None

    # Mattermost: /jarvis (status, private) and /trend jarvis <question> (a task, in channel)
    url = "/integrations/mattermost/command"
    hdr = {"content-type": "application/x-www-form-urlencoded"}
    r = await api.c.post(url, content="token=tok9&command=/jarvis&user_name=vijay&text=",
                         headers=hdr)  # fmt: skip
    j = r.json()
    assert j["response_type"] == "ephemeral" and "**Jarvis** is not running" in j["text"]
    assert "1 rules" in j["text"]
    r = await api.c.post(url, content="token=tok9&command=/trend&user_name=vijay"
                         "&text=jarvis+why+did+gold+drop%3F", headers=hdr)  # fmt: skip
    j = r.json()
    assert j["response_type"] == "in_channel" and "why did gold drop?" in j["text"]
    t = await api.pool.fetchrow("SELECT * FROM jarvis_tasks ORDER BY id DESC LIMIT 1")
    assert t["created_by"] == "mattermost:vijay" and t["origin"] == "owner"
    assert "why did gold drop?" in t["prompt"] and t["model"] == "claude-opus-5-5"
    audit = await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'jarvis.ask'")
    assert audit == 1
