"""Jarvis in the app: the page's state, the live feed (only newer steps), a task with its steps,
asking (audited, deep model, budget, off without a key), steer / write it up now / cancel."""

from datetime import UTC, datetime, timedelta

import pytest

from api.routes import jarvis as jarvis_routes
from engine.jarvis import engine as E
from engine.jarvis import screen
from engine.jarvis import tools as T


class _Usage:
    input_tokens = 900
    output_tokens = 60


class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Reply:
    def __init__(self, text, stop="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop
        self.usage = _Usage()


class FakeScreen:
    """Stands in for the small model: answers with canned JSON, records each request."""

    def __init__(self):
        self.calls = []
        self.reply = '{"kind": "none"}'
        self.messages = self

    async def create(self, **kw):
        self.calls.append(kw)
        if self.reply == "boom":
            raise RuntimeError("api down")
        return _Reply(self.reply)


@pytest.fixture(autouse=True)
def fake_screen(monkeypatch):
    f = FakeScreen()
    monkeypatch.setattr(jarvis_routes, "_screen_client", lambda key: f)
    return f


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
    t = await E.create_task(pool, origin="event", trigger_kind="loss_streak", title="Losing streak",
                            prompt="p", model="claude-opus-5-5")  # fmt: skip
    await E.step(pool, t, "act", "pause_strategy(BTCUSD) -> paused", {"tier": "safe"}, 0.01)
    await pool.execute(
        "INSERT INTO jarvis_memory (kind, symbol, text) VALUES ('pattern', 'BTCUSD', 'x')"
    )
    d = (await api.c.get("/jarvis")).json()
    assert d["on"] and not d["running"] and d["budget"] == {"spent": 0.0, "limit": 1.0}
    # the chart's spend pill reads the same numbers, without the rest of the page
    # plan: the Claude plan usage, None while the plan is off
    assert (await api.c.get("/jarvis/budget")).json() == {**d["budget"], "plan": None}
    assert d["today"] == {"thoughts": 1, "asked": 0, "actions": 1}
    assert d["tasks"][0]["title"] == "Losing streak" and d["memory"]["counts"] == {"pattern": 1}
    assert [m["symbol"] for m in d["market"]] == ["BTCUSD", "XAUTUSD"]
    assert d["book"]["trades"] == 0 and not d["book"]["ready"] and d["book"]["open"] == []
    assert d["book"]["verdicts"]["text"] == "none graded yet"
    desk = {x["symbol"]: x for x in d["desk"]["symbols"]}
    assert desk["BTCUSD"]["regime"]["zone"] == "UNKNOWN"  # no price history in the test
    assert desk["XAUTUSD"]["circuit"]["state"] == "TRADING_ALLOWED"
    assert {x["tier"] for x in d["tools"]} == {"read", "safe", "paper", "trade", "propose"} and d[
        "kill"
    ] is False

    feed = (await api.c.get("/jarvis/steps")).json()
    assert [s["kind"] for s in feed["items"]] == ["trigger", "act"]
    assert (await api.c.get(f"/jarvis/steps?after={feed['last']}")).json()["items"] == []
    full = (await api.c.get(f"/jarvis/tasks/{t}")).json()
    assert full["prompt"] == "p" and len(full["steps"]) == 2

    r = await api.req("POST", "/jarvis/ask", json={"text": "Explain how gold did today"})
    assert r.status_code == 200
    q = r.json()["id"]
    row = await pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", q)
    assert row["origin"] == "owner" and row["model"] == "claude-sonnet-5-5"
    assert "<question>" in row["prompt"] and row["created_by"] == "user:vijay"
    assert "Hindi" not in row["prompt"] and "Kannada" not in row["prompt"]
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


async def test_quick_answers_come_from_the_apps_data_without_ai(api):
    await api.create_user()
    await api.login()
    pool = api.pool
    await pool.execute(
        "INSERT INTO mark_prices (symbol, ts, price) VALUES"
        " ('BTCUSD', now() - interval '2 hours', 46000), ('BTCUSD', now(), 47101.5)"
    )
    r = await api.req("POST", "/jarvis/ask", json={"text": "what's the price of the BTC now"})
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["quick"] == "price"
    row = await pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    assert (row["status"], row["model"], row["trigger_kind"], float(row["cost_usd"])) == (
        "done", "none", "quick", 0.0)  # fmt: skip
    assert (
        row["answer"].startswith("Bitcoin is at 47,101.5")
        and "+2.4% in the last hour" in row["answer"]
    )
    steps = await pool.fetch("SELECT kind, title FROM jarvis_steps WHERE task_id = $1", row["id"])
    assert [s["kind"] for s in steps] == ["answer"] and "no AI, $0" in steps[0]["title"]
    # answered even over budget and with Jarvis off: no AI is used
    await pool.execute("UPDATE jarvis_tasks SET cost_usd = 5 WHERE id <> $1", row["id"])
    asks = [
        ("are you awake", "awake"), ("my positions", "positions"),
        ("show open orders", "orders"), ("today's P&L", "pnl"), ("any news?", "news"),
        ("how much have you spent today", "budget"), ("is the kill switch on", "kill"),
        ("btc key levels", "levels"), ("how did the bots do today", "trades"),
        ("is the autopilot running", "bots"), ("what's the btc trend", "trend"),
        ("is everything running", "health"), ("why no BTC trades today?", "why_no_trades"),
        ("what time is it", "time"),
    ]  # fmt: skip
    for text, kind in asks:
        r = await api.req("POST", "/jarvis/ask", json={"text": text})
        assert r.status_code == 200 and r.json()["quick"] == kind, (text, r.json())
        assert await pool.fetchval("SELECT answer FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    api.app.state.core.settings = api.app.state.core.settings.model_copy(
        update={"anthropic_api_key": ""}
    )
    assert (await api.req("POST", "/jarvis/ask", json={"text": "gold price"})).status_code == 200
    # a view still needs the AI (refused here: Jarvis is off)
    r = await api.req("POST", "/jarvis/ask", json={"text": "should I buy btc now"})
    assert r.status_code == 503
    assert await pool.fetchval("SELECT count(*) FROM jarvis_tasks WHERE status = 'queued'") == 0


async def test_ask_in_hindi_or_kannada(api):
    await api.create_user()
    await api.login()
    pool = api.pool
    # the answer follows the question's words, whatever the mic was set to
    for text, mic, word in (
        ("sona kaisa hai?", "kn", "Hindi"),
        ("nanna plan enu ide nange heli", "hi", "Kannada"),
        ("how is gold doing today?", "kn", None),
    ):
        r = await api.req("POST", "/jarvis/ask", json={"text": text, "lang": mic})
        assert r.status_code == 200
        p = await pool.fetchval("SELECT prompt FROM jarvis_tasks WHERE id = $1", r.json()["id"])
        if word:
            assert f"Answer in simple spoken {word}" in p and "BTCUSD" in p
        else:
            assert "Answer in simple spoken" not in p
    r = await api.req("POST", "/jarvis/ask", json={"text": "hola", "lang": "es"})
    assert r.status_code == 422


async def test_a_question_stays_on_the_page_under_many_event_thoughts(api):
    await api.create_user()
    await api.login()
    pool = api.pool
    q = (await api.req("POST", "/jarvis/ask", json={"text": "why no BTC trades today?"})).json()
    for i in range(20):  # a busy day: 20 newer thoughts on alerts
        await E.create_task(pool, origin="event", trigger_kind="alert", title=f"alert {i}",
                            prompt="p", model="claude-sonnet-5-5")  # fmt: skip
    d = (await api.c.get("/jarvis")).json()
    ids = [t["id"] for t in d["tasks"]]
    assert q["id"] in ids and len(ids) == 16  # the newest 15 + the question
    assert ids == sorted(ids, reverse=True)


async def test_ask_refused_when_jarvis_is_off(api):
    await api.create_user()
    await api.login()
    api.app.state.core.settings = api.app.state.core.settings.model_copy(
        update={"anthropic_api_key": ""}
    )
    r = await api.req("POST", "/jarvis/ask", json={"text": "why did my last trade lose"})
    assert r.status_code == 503 and r.json()["detail"]["error"] == "jarvis_off"


async def test_debate_one_trade_from_the_chart(api):
    """The chart's Debate button: bull vs bear on a trade the owner has not placed. It queues a
    thought with the debate ask; it never places anything; bad sides are refused."""
    await api.create_user()
    await api.login()
    pool = api.pool
    body = {"symbol": "btcusd", "side": "buy", "entry": 50000, "stop": 49700, "target": 50600,
            "source": "SMC signal 15m"}  # fmt: skip
    r = await api.req("POST", "/jarvis/debate", json=body)
    assert r.status_code == 200, r.text
    t = await pool.fetchrow(
        "SELECT title, prompt, status FROM jarvis_tasks WHERE id = $1", r.json()["id"]
    )
    assert t["status"] == "queued" and t["title"].startswith("Debate: BUY BTCUSD at 50000")
    assert "SMC signal 15m" in t["prompt"] and "**Bull:**" in t["prompt"]
    assert "NOT placed" in t["prompt"] and "cannot place" in t["prompt"]
    assert await pool.fetchval("SELECT count(*) FROM order_intents") == 0
    for bad in ({**body, "stop": 50100}, {**body, "side": "sell"}, {**body, "target": 49000},
                {**body, "extra": 1}, {**body, "entry": 0}):  # fmt: skip
        assert (await api.req("POST", "/jarvis/debate", json=bad)).status_code == 422, bad
    sell = {**body, "side": "sell", "stop": 50300, "target": 49400}
    assert (await api.req("POST", "/jarvis/debate", json=sell)).status_code == 200
    # kept to be graded: with no target the plan is graded at 2R
    no_tgt = {k: v for k, v in sell.items() if k != "target"}
    assert (await api.req("POST", "/jarvis/debate", json=no_tgt)).status_code == 200
    rows = await pool.fetch("SELECT * FROM jarvis_debates ORDER BY id")
    assert [(x["side"], float(x["target"])) for x in rows] == [
        ("buy", 50600), ("sell", 49400), ("sell", 49400)]  # fmt: skip
    assert rows[0]["source"] == "SMC signal 15m" and rows[0]["verdict"] is None
    api.app.state.core.settings = api.app.state.core.settings.model_copy(
        update={"anthropic_api_key": ""}
    )
    r = await api.req("POST", "/jarvis/debate", json=body)
    assert r.status_code == 503 and r.json()["detail"]["error"] == "jarvis_off"


async def test_debate_verdicts_graded_by_the_price(api):
    """A debate's verdict is stored when the thought ends, then the plan is replayed on the 1m
    candles after it: AGREE is right when the target came first, DISAGREE when the stop did."""
    from datetime import timedelta

    from engine.jarvis import book

    await api.create_user()
    await api.login()
    pool = api.pool
    ids = []
    for side, stop, target in (
        ("buy", 49700, 50600),
        ("buy", 49700, 50600),
        ("sell", 50300, 49400),
    ):
        body = {"symbol": "BTCUSD", "side": side, "entry": 50000, "stop": stop, "target": target}
        ids.append((await api.req("POST", "/jarvis/debate", json=body)).json()["id"])
    for tid, v in zip(ids, ("AGREE", "DISAGREE", "CAUTION"), strict=True):
        await pool.execute(
            "UPDATE jarvis_tasks SET status = 'done', answer = $2 WHERE id = $1",
            tid, f"**Bull:** a\n**Bear:** b\n**Verdict:** {v} - because",
        )  # fmt: skip
        assert await book.save_debate(pool, tid) == v
    assert await book.save_debate(pool, ids[0]) is None  # once
    ts = await pool.fetchval("SELECT min(ts) FROM jarvis_debates")
    # the price rallies to 50700: the buys reach their target, the sell its stop
    for k, px in enumerate([50100, 50400, 50700]):
        await pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
            " source) VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 0, false, 't')",
            ts + timedelta(minutes=k + 1), px,
        )  # fmt: skip
    assert await book.grade_debates(pool, ts + timedelta(minutes=2)) == 0  # too soon
    assert await book.grade_debates(pool, ts + timedelta(hours=1)) == 3
    got = [(x["verdict"], x["outcome"], float(x["r"]))
           for x in await pool.fetch("SELECT * FROM jarvis_debates ORDER BY id")]  # fmt: skip
    assert got == [("AGREE", "target", 2.0), ("DISAGREE", "target", 2.0), ("CAUTION", "stop", -1.0)]
    s = await book.debate_score(pool)
    assert (s["agree_right"], s["agree"], s["disagree_right"], s["disagree"]) == (1, 1, 0, 1)
    assert s["caution"] == 1 and s["accuracy"] == 0.5
    assert s["text"] == "AGREE right 1 of 1, DISAGREE right 0 of 1 (50% right), CAUTION 1"
    # a plan neither side reached expires after 3 days at the last close
    body = {"symbol": "BTCUSD", "side": "buy", "entry": 50700, "stop": 50000, "target": 52000}
    tid = (await api.req("POST", "/jarvis/debate", json=body)).json()["id"]
    await pool.execute("UPDATE jarvis_tasks SET answer = 'Verdict: AGREE' WHERE id = $1", tid)
    await book.save_debate(pool, tid)
    t2 = await pool.fetchval("SELECT ts FROM jarvis_debates WHERE task_id = $1", tid)
    await pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ('BTCUSD', '1m', $1, 51050, 51050, 51050, 51050, 0, false, 't')",
        t2 + timedelta(minutes=5),
    )
    assert await book.grade_debates(pool, t2 + timedelta(hours=2)) == 0  # still open
    assert await book.grade_debates(pool, t2 + timedelta(hours=73)) == 1
    r = await pool.fetchrow("SELECT outcome, r FROM jarvis_debates WHERE task_id = $1", tid)
    assert r["outcome"] == "expired" and float(r["r"]) == 0.5
    # a debate whose symbol has no candles in its whole window is closed unscored (it must not
    # wait for ever), and one still without a verdict is not "waiting for the price"
    gold = {"symbol": "XAUTUSD", "side": "sell", "entry": 4000, "stop": 4010}
    g1 = (await api.req("POST", "/jarvis/debate", json=gold)).json()["id"]
    await api.req("POST", "/jarvis/debate", json={**gold, "entry": 4001})  # no verdict yet
    await pool.execute("UPDATE jarvis_tasks SET answer = 'Verdict: DISAGREE' WHERE id = $1", g1)
    await book.save_debate(pool, g1)
    assert (await book.debate_score(pool))["waiting"] == 1
    t3 = await pool.fetchval("SELECT ts FROM jarvis_debates WHERE task_id = $1", g1)
    assert await book.grade_debates(pool, t3 + timedelta(hours=73)) == 1
    r = await pool.fetchrow("SELECT outcome, r FROM jarvis_debates WHERE task_id = $1", g1)
    assert r["outcome"] == "expired" and r["r"] is None
    s = await book.debate_score(pool)
    assert (s["disagree"], s["waiting"]) == (1, 0)  # unscored: not in the accuracy
    # Jarvis reads them (and its record carries the score)
    c = T.Ctx(pool, None, None)
    tier, text, ok = await T.run_tool(c, "debates", {})
    assert ok and tier == "read"
    assert "AGREE right 2 of 2" in text and "BUY @ 50,000.00" in text and "target +2.00R" in text
    assert "DISAGREE, expired (no candles to grade it)" in text
    assert "Chart debates: AGREE right 2 of 2" in book.record_text(await book.record(pool))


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
    assert "why did gold drop?" in t["prompt"] and t["model"] == "claude-sonnet-5-5"
    audit = await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'jarvis.ask'")
    assert audit == 1
    # a plain fact from Mattermost: answered in the reply, from the app's data
    r = await api.c.post(url, content="token=tok9&command=/trend&user_name=vijay"
                         "&text=jarvis+is+the+kill+switch+on%3F", headers=hdr)  # fmt: skip
    j = r.json()
    assert "The kill switch is off." in j["text"] and "no AI" in j["text"]
    t = await api.pool.fetchrow("SELECT * FROM jarvis_tasks ORDER BY id DESC LIMIT 1")
    assert (t["status"], t["model"], t["created_by"]) == ("done", "none", "mattermost:vijay")


async def test_needs_you_undo_approve_with_step_up_reject_and_build_list(api):
    from engine.common.trading.limits import LimitStore
    from engine.jarvis import tools as T

    await api.create_user()
    await api.login()
    pool = api.pool
    c = T.Ctx(pool, None, None)
    await T.run_tool(c, "pause_strategy", {"strategy": "ob_bands", "reason": "losing"})
    cid = c.change
    store = LimitStore(pool)
    await store.set("bad_hours_mode", "block", actor="user:vijay")
    await T.run_tool(c, "propose", {"kind": "risk_limits", "why": "one bad week only",
                                    "changes": {"bad_hours_mode": "warn"}})  # fmt: skip
    # one of the removed autopilot, still open from before the update
    await pool.execute(
        "INSERT INTO jarvis_proposals (kind, symbol, args, title, why, evidence, expires_at)"
        " VALUES ('go_live', 'BTCUSD', '{}', 'Turn the BTCUSD autopilot LIVE', 'w', '',"
        " now() + interval '1 day')"
    )
    await T.run_tool(c, "suggest_build", {"title": "Funding alert", "why": "funding hit 2 longs",
                                          "evidence": "trades 41, 57"})  # fmt: skip

    d = (await api.c.get("/jarvis")).json()
    assert [p["kind"] for p in d["proposals"]] == ["go_live", "risk_limits"]
    assert d["changes"][0]["id"] == cid and d["ideas"][0]["title"] == "Funding alert"

    # undo: the bot trades again, so it needs step-up
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/changes/{cid}/undo")
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("POST", f"/jarvis/changes/{cid}/undo")
    assert r.status_code == 200 and r.json()["undone"]
    assert (await api.req("POST", f"/jarvis/changes/{cid}/undo")).status_code == 409

    # the old card of the removed autopilot can only say so
    gl = next(p for p in d["proposals"] if p["kind"] == "go_live")
    r = await api.req("POST", f"/jarvis/proposals/{gl['id']}/approve")
    assert r.status_code == 409 and "was removed" in r.json()["detail"]["detail"]
    q = "SELECT status FROM jarvis_proposals WHERE id = $1"
    assert await pool.fetchval(q, gl["id"]) == "failed"

    rl = next(p for p in d["proposals"] if p["kind"] == "risk_limits")
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/proposals/{rl['id']}/approve")
    assert r.status_code == 403  # looser always asks for the code
    assert await pool.fetchval(q, rl["id"]) == "pending"
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{rl['id']}/approve")
    assert r.status_code == 200 and (await store.load(None)).bad_hours_mode == "warn"
    assert (await api.req("POST", f"/jarvis/proposals/{rl['id']}/approve")).status_code == 409
    await store.set("bad_hours_mode", "block", actor="user:vijay")
    await T.run_tool(c, "propose", {"kind": "risk_limits", "why": "one bad week only",
                                    "changes": {"bad_hours_mode": "warn"}})  # fmt: skip
    rid = await pool.fetchval("SELECT max(id) FROM jarvis_proposals")
    assert (await api.req("POST", f"/jarvis/proposals/{rid}/reject")).json()["status"] == (
        "rejected"
    )
    actions = {r["action"] for r in await pool.fetch("SELECT action FROM audit_log")}
    assert {"jarvis.undo", "jarvis.approve", "jarvis.reject"} <= actions

    ideas = (await api.c.get("/jarvis/ideas")).json()
    assert (
        "**Funding alert**" in ideas["markdown"] and "Evidence: trades 41, 57" in ideas["markdown"]
    )
    iid = ideas["items"][0]["id"]
    r = await api.req("POST", f"/jarvis/ideas/{iid}", json={"status": "done"})
    assert r.json()["status"] == "done" and (await api.c.get("/jarvis/ideas")).json()["items"] == []
    r = await api.req("POST", f"/jarvis/ideas/{iid}", json={"status": "open"})
    assert r.status_code == 200

    # the build list to Claude as ONE drafted change; dropping it puts the ideas back
    await pool.execute(
        "INSERT INTO jarvis_ideas (title, why, evidence) VALUES ('Second idea', 'because it helps',"
        " NULL)"
    )
    ids = [i["id"] for i in (await api.c.get("/jarvis/ideas")).json()["items"]]
    assert len(ids) == 2
    r = await api.req("POST", "/jarvis/ideas/send", json={"ids": ids})
    assert r.status_code == 201
    cid = r.json()["id"]
    ch = await pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)
    assert ch["status"] == "proposed" and ch["title"].startswith("Build list: ")
    assert "(+1 more)" in ch["title"]
    assert "1. " in ch["request"] and "2. Second idea: because it helps" in ch["request"]
    assert "Evidence: trades 41, 57" in ch["request"]
    assert (await api.c.get("/jarvis/ideas")).json()["items"] == []
    sent = (await api.c.get("/jarvis/ideas?status=sent")).json()["items"]
    assert {i["code_change_id"] for i in sent} == {cid}
    assert (await api.req("POST", "/jarvis/ideas/send", json={"ids": ids})).status_code == 422
    assert (await api.req("POST", f"/jarvis/code/{cid}/reject")).json()["status"] == "rejected"
    back = (await api.c.get("/jarvis/ideas")).json()["items"]
    assert sorted(i["id"] for i in back) == sorted(ids)
    assert all(not i["code_change_id"] for i in back)
    assert (await api.req("POST", "/jarvis/ideas/send", json={"ids": []})).status_code == 422


async def test_jarvis_book_switch_ready_card_and_heads_up(api):
    """Jarvis's own book: live is refused without a ready record, needs step-up with one (the
    "I'm ready" card approves through the same checks); paper / off and lower caps never ask;
    the heads-up feed returns its position checks and the ready card after `since`."""
    from engine.jarvis import book

    await api.create_user()
    await api.login()
    pool = api.pool
    d = (await api.c.get("/jarvis")).json()
    assert d["book"]["mode"] == "paper" and d["env"] == "testnet" and d["watching"] == []
    r = await api.req("PUT", "/jarvis/book", json={"mode": "live"})
    assert r.status_code == 409 and "not ready for live" in r.json()["detail"]["detail"]
    t0 = datetime.now(UTC) - timedelta(days=20)
    for i in range(60):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, r_mult)"
            " VALUES ('paper', 'jarvis', 'BTCUSD', 'buy', 1, 100, 99, 102, 5, $1, $2, $2, 'tp',"
            " $3)",
            f"j{i}", t0 + timedelta(hours=i), 1.5 if i % 3 else -1.0,
        )  # fmt: skip
    since = (await api.c.get("/jarvis/heads-up")).json()["now"]
    assert (await api.c.get("/jarvis/heads-up", params={"since": since})).json()["items"] == []

    class Bus:
        async def publish_json(self, *a, **k):
            return None

    pid = await book.propose_ready(pool, Bus())
    tid = await E.create_task(
        pool, origin="event", trigger_kind="position_BTCUSD", title="Your position: BTCUSD long",
        prompt="p", model="m",
    )  # fmt: skip
    await pool.execute(
        "UPDATE jarvis_tasks SET status = 'done', answer = 'No stop. Put one at 49,400.',"
        " finished_at = now() WHERE id = $1",
        tid,
    )
    items = (await api.c.get("/jarvis/heads-up", params={"since": since})).json()["items"]
    assert [i["key"] for i in items] == [f"p{pid}", f"t{tid}"]
    assert items[1]["text"].startswith("No stop") and items[0]["proposal"] == pid

    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/proposals/{pid}/approve")
    assert r.status_code == 403  # going live always asks for the code
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{pid}/approve")
    assert r.status_code == 200 and r.json()["changed"] == {"mode": "live"}
    assert (await book.state(pool))["mode"] == "live"
    await api.expire_stepup()
    r = await api.req("PUT", "/jarvis/book", json={"live_risk_usd": 10})
    assert r.status_code == 403  # more live risk asks again
    r = await api.req("PUT", "/jarvis/book", json={"live_max_day": 1})
    assert r.status_code == 200 and r.json()["changed"] == {"live_max_day": 1}
    r = await api.req("PUT", "/jarvis/book", json={"mode": "paper"})
    assert r.status_code == 200 and (await book.state(pool))["mode"] == "paper"
    actions = {r["action"] for r in await pool.fetch("SELECT action FROM audit_log")}
    assert {"jarvis.book", "jarvis.approve"} <= actions
    assert (await api.req("PUT", "/jarvis/book", json={"live_risk_usd": 99})).status_code == 422


async def test_backtest_lab_start_list_and_heads_up(api):
    """The lab from the app: needs stored history, one run at a time, audited; the result and
    its spoken heads-up."""
    await api.create_user()
    await api.login()
    pool = api.pool
    empty = (await api.c.get("/jarvis/backtests")).json()
    assert empty["latest"] is None and empty["max_days"] == {"bybit": 1095, "delta": 730}
    r = await api.req("POST", "/jarvis/backtests", json={"source": "delta"})
    assert r.status_code == 422 and "backfill" in r.json()["detail"]["detail"]
    await pool.execute(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BYBIT:BTCUSD', '1m', false, now() - interval '900 days', 1, 1, 1, 1, 'bybit')"
    )
    since = (await api.c.get("/jarvis/heads-up")).json()["now"]
    r = await api.req("POST", "/jarvis/backtests", json={"days": 1095})
    assert r.status_code == 202 and "3 years of Bybit history" in r.json()["message"]
    rid = r.json()["id"]
    assert (await api.req("POST", "/jarvis/backtests", json={})).status_code == 409
    assert (await api.req("POST", "/jarvis/backtests", json={"days": 2000})).status_code == 422
    await pool.execute(
        "UPDATE jarvis_backtests SET status = 'done', finished_at = now(), summary = $2,"
        " rows = $3::jsonb WHERE id = $1",
        rid, "Backtest done: 1 promising.",
        '[{"strategy": "mtf_trend", "label": "MTF trend", "symbol": "BTCUSD", "verdict":'
        ' "promising", "trades": 40}]',
    )  # fmt: skip
    d = (await api.c.get("/jarvis/backtests")).json()
    assert d["latest"]["id"] == rid and d["latest"]["rows"][0]["verdict"] == "promising"
    assert d["latest"]["symbols"] == ["BTCUSD", "XAUTUSD"] and d["latest"]["source"] == "bybit"
    items = (await api.c.get("/jarvis/heads-up", params={"since": since})).json()["items"]
    assert items == [{"key": f"b{rid}", "ts": items[0]["ts"], "title": f"Backtest #{rid} done",
                      "text": "Backtest done: 1 promising.", "backtest": rid}]  # fmt: skip
    assert (
        await pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'jarvis.backtest'") == 1
    )


async def test_code_changes_draft_send_merge_reject(api):
    from engine.tests.integration.test_jarvis_codeflow import FakeGitHub

    await api.create_user()
    await api.login()
    pool = api.pool
    r = await api.req("POST", "/jarvis/code", json={
        "title": "Gold session shading", "request": "Shade London and New York on the XAUT chart.",
        "acceptance": "Two bands a day"})  # fmt: skip
    assert r.status_code == 201
    cid = r.json()["id"]
    r = await api.req(
        "POST",
        "/jarvis/code",
        json={"title": "Withdraw profits", "request": "Withdraw profits to the bank every Friday."},
    )
    assert r.status_code == 422 and r.json()["detail"]["error"] == "refused"
    r = await api.req("GET", "/jarvis/code")
    assert r.json()["configured"] is False and r.json()["changes"][0]["status"] == "proposed"
    r = await api.req("POST", f"/jarvis/code/{cid}/send")
    assert r.status_code == 409 and r.json()["detail"]["error"] == "not_set_up"

    gh = FakeGitHub()
    api.app.state.core.github = gh
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/code/{cid}/send")
    assert r.status_code == 403 and not gh.issues  # sending always asks for the code
    await api.step_up()
    r = await api.req("POST", f"/jarvis/code/{cid}/send")
    assert r.status_code == 200 and r.json()["issue"] == 40
    ch = (await api.req("GET", "/jarvis/code")).json()["changes"][0]
    assert ch["status"] == "sent" and ch["issue_url"] == "https://github.com/owner/repo/issues/40"

    r = await api.req("POST", f"/jarvis/code/{cid}/merge", json={"confirm": "DEPLOY"})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "not_ready"
    await pool.execute(
        "UPDATE jarvis_code_changes SET status = 'ready', pr_number = 100, head_sha = $2"
        " WHERE id = $1", cid, "a" * 40)  # fmt: skip
    gh.prs[100] = {"state": "open", "merged": False, "head": {"sha": "a" * 40}}
    r = await api.req("POST", f"/jarvis/code/{cid}/merge", json={"confirm": "yes"})
    assert r.status_code == 400
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/code/{cid}/merge", json={"confirm": "DEPLOY"})
    assert r.status_code == 403 and not gh.merged
    await api.step_up()
    r = await api.req("POST", f"/jarvis/code/{cid}/merge",
                      json={"confirm": "DEPLOY", "when_flat": True})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "merged"
    assert gh.merged == [(100, "a" * 40)]
    r = await api.req("POST", f"/jarvis/code/{cid}/reject")
    assert r.status_code == 409  # merged: too late to drop
    acts = {x["action"] for x in await pool.fetch("SELECT action FROM audit_log")}
    assert {"jarvis.code.draft", "jarvis.code.send", "jarvis.code.merge"} <= acts

    r = await api.req(
        "POST",
        "/jarvis/code",
        json={"title": "Spoken fills", "request": "Say each fill aloud on the Jarvis screen."},
    )
    other = r.json()["id"]
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/code/{other}/reject")  # dropping never asks
    assert r.status_code == 200 and r.json()["status"] == "rejected"


async def test_screen_reader_turns_odd_wording_into_a_command(api, fake_screen):
    await api.create_user()
    await api.login()
    pool = api.pool
    fake_screen.reply = (
        '{"kind": "chart", "symbol": "XAUTUSD", "res": "15m", "full": false, "draw": true,'
        ' "trend": "unchanged", "zones": "on", "va": "unchanged", "ob": "off", "page": "none"}'
    )
    r = await api.req(
        "POST", "/jarvis/ask", json={"text": "get the yellow metal up on the quarter-hour view"}
    )
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert r.json()["screen"] == {
        "kind": "chart", "symbol": "XAUTUSD", "res": "15m", "full": False, "draw": True,
        "overlays": {"zones": True, "ob": False},
    }  # fmt: skip
    call = fake_screen.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["thinking"] == {"type": "disabled"}
    assert call["output_config"]["format"]["schema"]["additionalProperties"] is False
    row = await pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    assert (row["status"], row["trigger_kind"], row["model"]) == (
        "done",
        "screen",
        "claude-haiku-5-5",
    )
    assert 0 < float(row["cost_usd"]) < 0.001 and "gold 15m chart" in row["answer"]

    # "not a command": queued for Jarvis as before, the reader's cents counted on that task
    fake_screen.reply = (
        '{"kind": "none", "symbol": "none", "res": "none", "full": false, "draw": false,'
        ' "trend": "unchanged", "zones": "unchanged", "va": "unchanged", "ob": "unchanged",'
        ' "page": "none"}'
    )
    r = await api.req(
        "POST", "/jarvis/ask", json={"text": "show me what you think of the gold view"}
    )
    assert r.json()["status"] == "queued" and "screen" not in r.json()
    assert (
        float(
            await pool.fetchval("SELECT cost_usd FROM jarvis_tasks WHERE id = $1", r.json()["id"])
        )
        > 0
    )
    # an error falls through to Jarvis too; plain questions and trade words never call it
    fake_screen.reply = "boom"
    assert (
        await api.req("POST", "/jarvis/ask", json={"text": "open the yellow metal thing"})
    ).json()["status"] == "queued"
    n = len(fake_screen.calls)
    for text in ["Explain how gold did today", "should I buy btc on the 15m chart"]:
        assert (await api.req("POST", "/jarvis/ask", json={"text": text})).json()[
            "status"
        ] == "queued"
    assert len(fake_screen.calls) == n
    # a page; an unknown page is not a command
    fake_screen.reply = '{"kind": "page", "page": "/orders"}'
    r = await api.req("POST", "/jarvis/ask", json={"text": "take me where my pending stuff is"})
    assert r.json()["screen"] == {"kind": "page", "path": "/orders"}

    # the owner said yes to "Did you mean …?": logged for free, listed with the reader's
    r = await api.req(
        "POST",
        "/jarvis/screen-log",
        json={"text": "is the gold 15 chart there", "command": "Opening the gold 15m chart"},
    )
    assert r.status_code == 200
    row = await pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    assert (row["trigger_kind"], row["model"], float(row["cost_usd"])) == (
        "screen_guess",
        "none",
        0.0,
    )
    items = (await api.c.get("/jarvis/screen-log")).json()["items"]
    assert [i["how"] for i in items] == ["guess", "model", "model"]
    assert items[0]["text"] == "is the gold 15 chart there"


def test_looks_like_screen_and_command():
    assert screen.looks_like_screen("can you get gold up on the quarter hour view")
    assert not screen.looks_like_screen("why did gold fall")
    assert not screen.looks_like_screen("sell btc on this chart now")
    assert not screen.looks_like_screen("open " + "word " * 20)
    assert screen.command({"kind": "page", "page": "/nowhere"}) is None
    assert screen.command({"kind": "none"}) is None
    assert screen.command({"kind": "chart", "symbol": "ETH", "res": "9m"})["symbol"] == "BTCUSD"


async def test_questions_use_the_ask_model_or_fall_back_to_deep(api):
    await api.create_user()
    await api.login()
    st = api.app.state.core
    d = (await api.c.get("/jarvis")).json()
    assert d["models"]["ask"] == "claude-sonnet-5-5" and d["models"]["deep"] == "claude-opus-5-5"
    st.settings = st.settings.model_copy(update={"jarvis_ask_model": ""})
    r = await api.req("POST", "/jarvis/ask", json={"text": "Explain the gold plan for today"})
    row = await api.pool.fetchrow("SELECT model FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    assert row["model"] == "claude-opus-5-5"


async def test_guard_cards_approve_through_the_owners_own_routes(api):
    """risk_limits approves through PUT /risk-limits (a looser guard asks for the code);
    plan_off through the Positions switch."""
    from engine.common.trading.limits import LimitStore
    from engine.jarvis import tools as T

    await api.create_user()
    await api.login()
    pool = api.pool
    store = LimitStore(pool)
    await store.set("bad_hours_mode", "block", actor="user:vijay")
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 10, 50000, '{}')"
    )
    await pool.execute(
        "INSERT INTO position_plans (symbol, side, partial, set_by)"
        " VALUES ('BTCUSD', 1, true, 'me')"
    )
    c = T.Ctx(pool, None, None)
    why = "those hours were one bad week"
    await T.run_tool(c, "propose", {"kind": "risk_limits", "why": why,
                                    "changes": {"bad_hours_mode": "warn"}})  # fmt: skip
    await T.run_tool(c, "propose", {"kind": "plan_off", "why": why, "position": "BTCUSD",
                                    "turn": "partial"})  # fmt: skip
    d = (await api.c.get("/jarvis")).json()
    ids = {p["kind"]: p["id"] for p in d["proposals"]}
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/proposals/{ids['risk_limits']}/approve")
    assert r.status_code == 403 and (await store.load(None)).bad_hours_mode == "block"
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{ids['risk_limits']}/approve")
    assert r.status_code == 200 and r.json()["changed"] == {"bad_hours_mode": "warn"}
    assert (await store.load(None)).bad_hours_mode == "warn"
    r = await api.req("POST", f"/jarvis/proposals/{ids['plan_off']}/approve")
    assert r.status_code == 200
    q = "SELECT partial FROM position_plans WHERE symbol = 'BTCUSD'"
    assert await pool.fetchval(q) is False


async def test_needs_you_handles_the_position_cap(api):
    """A looser cap is a card that needs the code."""
    from engine.common.trading.limits import LimitStore
    from engine.jarvis import tools as T

    await api.create_user()
    await api.login()
    pool, store = api.pool, LimitStore(api.pool)
    await T.run_tool(T.Ctx(pool, None, None), "propose", {
        "kind": "risk_limits", "why": "wider stops this week",
        "changes": {"max_position_risk_pct": 2}})  # fmt: skip
    [card] = (await api.c.get("/jarvis")).json()["proposals"]
    assert "max_position_risk_pct" in card["title"]
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/proposals/{card['id']}/approve")
    assert r.status_code == 403 and (await store.load(None)).max_position_risk_pct == 1
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{card['id']}/approve")
    assert r.status_code == 200 and (await store.load(None)).max_position_risk_pct == 2


async def test_hindi_and_kannada_quick_answers(api, fake_screen):
    """A question in Kannada / Hindi script gets the same free quick answer; fixed answers come
    in that language for nothing, data answers through one small-model translation."""
    await api.create_user()
    await api.login()
    pool = api.pool
    await pool.execute(
        "INSERT INTO mark_prices (symbol, price, ts) VALUES ('BTCUSD', 61000, now())"
    )
    r = await api.req("POST", "/jarvis/ask", json={"text": "ಸಮಯ ಎಷ್ಟು", "lang": "kn"})
    assert r.json()["quick"] == "time" and not fake_screen.calls
    t = await pool.fetchrow("SELECT answer, cost_usd FROM jarvis_tasks WHERE id = $1",
                            r.json()["id"])  # fmt: skip
    assert t["answer"].startswith("ಭಾರತದಲ್ಲಿ ಈಗ ಸಮಯ") and float(t["cost_usd"]) == 0

    fake_screen.reply = "ಬಿಟ್‌ಕಾಯಿನ್ ಈಗ 61,000.0"
    r = await api.req("POST", "/jarvis/ask", json={"text": "ಬಿಟ್‌ಕಾಯಿನ್ ಬೆಲೆ ಎಷ್ಟು", "lang": "kn"})
    assert r.json()["quick"] == "price"
    [call] = fake_screen.calls
    assert "Kannada" in call["system"] and "61,000.0" in call["messages"][0]["content"]
    t = await pool.fetchrow("SELECT answer, cost_usd, model FROM jarvis_tasks WHERE id = $1",
                            r.json()["id"])  # fmt: skip
    assert t["answer"] == "ಬಿಟ್‌ಕಾಯಿನ್ ಈಗ 61,000.0" and float(t["cost_usd"]) > 0

    fake_screen.reply = "boom"  # translation down: the English answer still comes
    r = await api.req("POST", "/jarvis/ask", json={"text": "बिटकॉइन की कीमत", "lang": "hi"})
    t = await pool.fetchval("SELECT answer FROM jarvis_tasks WHERE id = $1", r.json()["id"])
    assert r.json()["quick"] == "price" and t.startswith("Bitcoin is at 61,000.0")


async def _ai_answered(pool, question, steps, via="text"):
    """An owner question the AI answered, with the tool steps it took."""
    tid = await pool.fetchval(
        "INSERT INTO jarvis_tasks (origin, trigger_kind, title, prompt, model, status, answer,"
        " created_by, via) VALUES ('owner', 'ask', $1, $2, 'm', 'done', 'ok', 'u', $3)"
        " RETURNING id",
        f"You asked: {question}", f"The owner asks:\n<question>\n{question}\n</question>", via,
    )  # fmt: skip
    for kind, tool, args in steps:
        await E.step(pool, tid, kind, tool, {"tool": tool, "input": args, "result": "x"})


async def test_free_brain_learns_from_questions_and_answers_them_without_ai(api, fake_screen):
    """Asked twice (spoken or typed) and answered by the AI from the same read tool, a question
    is learned in training and answered free from then on; the owner can switch it off; open
    questions, actions and built-in rules behave as they should."""
    await api.create_user()
    await api.login()
    pool = api.pool
    await _ai_answered(
        pool, "show me the market journal", [("tool", "journal", {"symbol": "BTCUSD"})]
    )
    journal = [("tool", "journal", {"symbol": "BTCUSD"})]
    await _ai_answered(pool, "show me the market journal", journal, via="voice")
    # acted (an action step): never learned; one-off wordings: not yet
    await _ai_answered(pool, "pause the autopilot please", [("act", "pause_strategy", {})])
    await _ai_answered(pool, "pause the autopilot please", [("act", "pause_strategy", {})])
    await _ai_answered(pool, "show the trade reviews", [("tool", "reviews", {})])

    r = await api.req("POST", "/jarvis/learned/train")
    assert r.status_code == 200 and r.json()["learned"] == ["journal market"]

    r = await api.req(
        "POST", "/jarvis/ask", json={"text": "market journal for gold", "via": "voice"}
    )
    assert r.json() == {"id": r.json()["id"], "status": "done", "free": "learned"}
    t = await pool.fetchrow("SELECT trigger_kind, via, cost_usd, answer FROM jarvis_tasks"
                            " WHERE id = $1", r.json()["id"])  # fmt: skip
    assert t["trigger_kind"] == "learned" and t["via"] == "voice" and float(t["cost_usd"]) == 0
    assert t["answer"] and not fake_screen.calls

    r = await api.req("GET", "/jarvis/learned")
    [item] = r.json()["items"]
    assert item["tools"] == ["journal"] and item["seen"] == 2 and item["voice"] == 1
    assert item["uses"] == 1 and item["enabled"]
    st = r.json()["stats"]
    assert st["learned"] == 1 and st["voice"] >= 2

    # built-in rule and the Time Machine: free without any training
    r = await api.req("POST", "/jarvis/ask", json={"text": "show my report card"})
    assert r.json()["free"] == "rule"
    r = await api.req(
        "POST",
        "/jarvis/ask",
        json={"text": "odds if I buy btc at 50,000 stop 49,500 target 51,000"},
    )
    assert r.json()["free"] == "odds"

    # open question: the AI
    r = await api.req("POST", "/jarvis/ask", json={"text": "why is the market journal so wrong"})
    assert r.json()["status"] == "queued"

    # switched off: that wording goes to the AI again, and training keeps it off
    assert (
        await api.req("PUT", f"/jarvis/learned/{item['id']}", json={"enabled": False})
    ).status_code == 200
    r = await api.req("POST", "/jarvis/ask", json={"text": "show me the market journal"})
    assert r.json()["status"] == "queued"
    await api.req("POST", "/jarvis/learned/train")
    assert not (await api.req("GET", "/jarvis/learned")).json()["items"][0]["enabled"]


async def test_ask_from_the_chart_chat_knows_the_chart(api):
    from api.routes.jarvis import ChartAt, chart_text

    await api.create_user()
    await api.login()
    gold = {"symbol": "XAUTUSD", "res": "15m"}
    r = await api.req(
        "POST", "/jarvis/ask", json={"text": "Should I buy or sell this right now?", "chart": gold}
    )
    assert r.status_code == 200 and r.json()["status"] == "queued", r.text
    prompt = await api.pool.fetchval(
        "SELECT prompt FROM jarvis_tasks WHERE id = $1", r.json()["id"]
    )
    assert "XAUTUSD chart (15m candles)" in prompt and "BUY, SELL or WAIT" in prompt
    assert "you place nothing" in prompt
    # the free answers read the chart's symbol when the question names none
    at = ChartAt(**gold)
    assert chart_text("what is the trend", at) == "what is the trend XAUTUSD"
    assert chart_text("bitcoin trend?", at) == "bitcoin trend?"
    assert chart_text("what is the trend", None) == "what is the trend"
    # a short question typed in the chart's chat goes to the AI, not "say that again"
    r = await api.req("POST", "/jarvis/ask", json={"text": "Analyse", "chart": gold})
    assert r.json()["status"] == "queued", r.text
    # an asked-from chart is checked: no odd symbols or timeframes
    bad = {"symbol": "BTC USD;", "res": "15m"}
    r = await api.req("POST", "/jarvis/ask", json={"text": "trend?", "chart": bad})
    assert r.status_code == 422


async def test_the_ask_window_goes_to_claude(api, settings):
    await api.create_user()
    await api.login()
    btc = {"symbol": "BTCUSD", "res": "7m"}

    async def ask(text, **kw):
        r = await api.req("POST", "/jarvis/ask", json={"text": text, "chat": True, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    # every chip and the wordings the free rules used to catch: Claude, with the chart
    for text in ("Buy or sell now?", "Analyse this chart", "Key support and resistance",
                 "What does smart money say?", "Is the trend with me?", "what is happening here",
                 "what is smart money doing", "my win rate"):  # fmt: skip
        assert (await ask(text, chart=btc))["status"] == "queued", text
    for text in ("How is my day going?", "How are the bots doing?", "Any news to watch?"):
        assert (await ask(text))["status"] == "queued", text
    # a plain number is still the app's own, at once
    assert (await ask("what time is it"))["quick"] == "time"
    assert (await ask("price?", chart=btc))["quick"] == "price"

    # Claude could not answer: the app's own chart reading, never the signals' status text
    r = await ask("Buy or sell now?", chart=btc, free=True)
    assert r["free"] == "rule" and r["why_free"] == "Claude could not answer"
    title = await api.pool.fetchval(
        "SELECT title FROM jarvis_steps WHERE task_id = $1 AND kind = 'answer'", r["id"]
    )
    assert "chart_story" in title
    # the budget is used: the same, not an error
    await api.pool.execute("UPDATE jarvis_tasks SET cost_usd = 5 WHERE id = $1", r["id"])
    r = await ask("Buy or sell now?", chart=btc)
    assert r["free"] == "rule" and "budget" in r["why_free"]


def test_chart_timeframe_in_minutes():
    from api.routes.jarvis import res_minutes

    assert [res_minutes(x) for x in ("7m", "15", "1h", "4h", "1d")] == [7, 15, 60, 240, 240]
