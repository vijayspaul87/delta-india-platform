"""A Claude model that is gone: the same request goes to the next model of the chain and the
switch is stored; every other error reaches the caller. Then the weekly check: a report only."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from engine.agents.reviewer import ReviewerAgent
from engine.analysis import modelcheck
from engine.analysis import tradereview as tr
from engine.common import claudecli, modelswitch
from engine.common import models as M
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import FakeClaude as FakeJarvis
from engine.tests.integration.test_jarvis_agent import text, use
from engine.tests.integration.test_reviewer_agent import REVIEW, FakeClaude, settings


def api_error(status, kind, cls):
    body = {"type": "error", "error": {"type": kind, "message": "model: x"}}
    r = httpx2.Response(status, request=httpx2.Request("POST", "https://x"), json=body)
    return cls("error", response=r, body=body)


def not_found():
    return api_error(404, "not_found_error", anthropic.NotFoundError)


def without(fake, gone, error=not_found):
    """The fake client, where the models in `gone` raise."""
    inner, asked = fake.beta.messages.create, []

    async def create(**kw):
        asked.append(kw["model"])
        if kw["model"] in gone:
            raise error()
        return await inner(**kw)

    fake.beta.messages.create = create
    fake.asked = asked
    return fake


async def call(pool, client):
    return await tr._call(
        settings(), client, "s", tr.SCHEMA, "x", pool=pool, purpose="trade_review"
    )


async def test_a_gone_model_moves_to_the_next_and_is_stored(pg_pool):
    fake = without(FakeClaude(), {M.OPUS})
    out, model = await call(pg_pool, fake)
    assert json.loads(out) == REVIEW and model == M.SONNET
    assert fake.asked == [M.OPUS, M.SONNET]
    assert fake.calls[0]["messages"] == [{"role": "user", "content": "x"}]  # the same request
    await call(pg_pool, fake)  # still gone: answered again, one row a day
    [row] = await modelswitch.recent(pg_pool)
    assert (row["task"], row["from_model"], row["to_model"]) == ("trade_review", M.OPUS, M.SONNET)
    assert row["reason"]
    # the bill names the model that answered
    assert {r["model"] for r in await pg_pool.fetch("SELECT model FROM ai_usage")} == {M.SONNET}


async def test_other_errors_never_switch(pg_pool):
    for status, kind, cls in (
        (429, "rate_limit_error", anthropic.RateLimitError),
        (400, "invalid_request_error", anthropic.BadRequestError),
        (529, "overloaded_error", anthropic.InternalServerError),
        (404, None, anthropic.NotFoundError),  # a proxy's 404, not the API's
    ):
        fake = without(FakeClaude(), {M.OPUS}, lambda a=(status, kind, cls): api_error(*a))
        with pytest.raises(tr.ReviewError):
            await call(pg_pool, fake)
        assert fake.asked == [M.OPUS], kind
    fake = without(FakeClaude(), set(M.CHAIN))  # nothing left: the error, no row
    with pytest.raises(tr.ReviewError, match="404"):
        await call(pg_pool, fake)
    assert fake.asked == list(M.CHAIN)
    assert await modelswitch.recent(pg_pool) == []


async def test_a_thought_carries_on_with_the_next_model(pg_pool, bus):
    turns = [[text("Checking."), use("t1", "health", {})], [text("All fine.")]]
    fake = without(FakeJarvis(turns), {M.OPUS})
    tid = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="q", prompt="q",
                              model=M.OPUS)  # fmt: skip
    assert await E.Thinker(settings(), pg_pool, bus, fake).work(tid) == "done"
    assert fake.asked == [M.OPUS, M.SONNET, M.SONNET]  # the second round starts on the new one
    assert fake.calls[0]["output_config"] == {"effort": "low"}  # as Sonnet is asked
    t = await pg_pool.fetchrow("SELECT model, answer FROM jarvis_tasks WHERE id = $1", tid)
    assert (t["model"], t["answer"]) == (M.SONNET, "All fine.")
    said = await pg_pool.fetch("SELECT title FROM jarvis_steps WHERE task_id = $1", tid)
    assert f"{M.OPUS} is not available: using {M.SONNET}" in [r["title"] for r in said]


async def test_the_claude_plan_moves_on_too(pg_pool, bus, tmp_path, monkeypatch):
    """`claude -p` as it really fails for an unknown model (is_error, 404, no model used)."""
    fake = tmp_path / "claude"
    fake.write_text(f"""#!/bin/sh
cat > /dev/null
case "$*" in
*"--model {M.OPUS}"*) echo '{{"type":"result","subtype":"success","is_error":true,\
"api_error_status":404,"result":"There is an issue with the selected model","modelUsage":{{}}}}'
  exit 1;;
*) echo '{{"type":"result","subtype":"success","is_error":false,"result":"hello",\
"modelUsage":{{"{M.SONNET}":{{}}}}}}';;
esac
""")
    fake.chmod(0o755)
    monkeypatch.setattr(claudecli, "HOME", str(tmp_path / "home"))
    # a key and the opt-in API retry: a gone model still goes to the plan's next model first
    s = Settings(claude_code_oauth_token="t", claude_cli_path=str(fake), anthropic_api_key="k",
                 ai_cli_fallback_api=True)  # fmt: skip
    assert await tr._call(s, None, "s", None, "x", pool=pg_pool) == ("hello", M.SONNET)
    tid = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="q", prompt="q",
                              model=M.OPUS)  # fmt: skip
    assert await E.Thinker(s, pg_pool, bus).work(tid) == "done"
    assert await pg_pool.fetchval("SELECT model FROM jarvis_tasks WHERE id = $1", tid) == M.SONNET
    assert {r["task"] for r in await modelswitch.recent(pg_pool)} == {"review", "jarvis"}


def test_a_run_that_already_worked_is_not_started_again():
    d = {"type": "result", "is_error": True, "api_error_status": 404, "result": "x"}
    with pytest.raises(claudecli.ModelGoneError):
        claudecli.parse(json.dumps(d).encode(), "m", False)
    for other in ({"modelUsage": {"m": {}}}, {"api_error_status": 429}):
        with pytest.raises(claudecli.CliError) as e:
            claudecli.parse(json.dumps({**d, **other}).encode(), "m", False)
        assert not modelswitch.is_gone(e.value)


class FakeList:
    """The Models API: what exists, by id; an alias is found by retrieve only."""

    def __init__(self, *rows):
        self.models = self
        self.rows = [SimpleNamespace(id=i, display_name=i.upper(), lifecycle=life, retires_at=on)
                     for i, life, on in rows]  # fmt: skip

    async def list(self, **kw):
        assert "retired" in kw["lifecycle"]
        for r in self.rows:
            yield r

    async def retrieve(self, name):
        for r in self.rows:
            if r.id.startswith(name):
                return r
        raise not_found()


async def test_weekly_check_reports_and_changes_nothing(pg_pool, bus):
    s = settings(ai_model="claude-opus-4-1", jarvis_screen_model="claude-haiku-4-5")
    before = s.model_dump()
    client = FakeList(
        ("claude-opus-5-6", "active", None),
        (M.OPUS, "active", None),
        (M.SONNET, "deprecated", datetime(2027, 3, 1, tzinfo=UTC)),
        ("claude-sonnet-4-6", "active", None),  # older: not offered
        (M.HAIKU, "retired", None),
        ("claude-haiku-4-5-20251001", "active", None),  # the setting's alias
        ("claude-fable-5-2", "active", None),  # another family: not an upgrade of ours
    )
    r = await modelcheck.weekly(pg_pool, bus, s, client)
    assert r["gone"] == [
        {"model": "claude-opus-4-1", "tasks": ["Analyst and trade reviews"]},
        {"model": M.HAIKU, "tasks": ["Fallback"]},
    ]
    assert [(x["model"], x["on"]) for x in r["retiring"]] == [(M.SONNET, "2027-03-01")]
    assert [x["model"] for x in r["newer"]] == ["claude-opus-5-5", "claude-opus-5-6"]
    assert s.model_dump() == before
    [(kind, d)] = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert kind == "models.weekly" and d["severity"] == "important"
    assert "Nothing was changed" in d["note"]
    # Jarvis reads the same
    await modelswitch.record(pg_pool, "checkin", M.SONNET, M.HAIKU, "gone")
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, settings=s), "model_status", {})
    assert ok and "- Analyst and trade reviews: claude-opus-4-1" in said
    assert f"checkin: {M.SONNET} -> {M.HAIKU}" in said and "GONE: claude-opus-4-1" in said


async def test_check_on_the_plan_alone_and_once_a_week(pg_pool, bus):
    sat = datetime(2026, 12, 19, 19, 45, tzinfo=UTC)
    await modelswitch.record(pg_pool, "review", M.OPUS, M.SONNET, "gone")
    agent = ReviewerAgent(Settings(claude_code_oauth_token="t", anthropic_api_key=""), pg_pool, bus)
    assert await agent.maybe_modelcheck(sat.replace(hour=12)) is None  # not yet
    r = await agent.maybe_modelcheck(sat)
    assert r is not None and r["listed"] is False and [x["model"] for x in r["gone"]] == [M.OPUS]
    assert "needs an API key" in modelcheck.report_text(r)
    await bus.redis.delete(f"{bus.prefix}reviewer:models")
    assert await agent.maybe_modelcheck(sat) is None  # done this week


async def test_switch_is_announced_once(pg_pool):
    """A switch to a smaller model reaches the owner once, not on every call."""
    from engine.common import modelswitch

    class _Bus:
        def __init__(self):
            self.sent = []

        async def publish_json(self, stream, kind, data):
            self.sent.append(kind)

    await modelswitch.record(pg_pool, "jarvis", "claude-opus-5-5", "claude-sonnet-5-5", "gone")
    bus = _Bus()
    assert await modelswitch.announce(pg_pool, bus) == 1
    assert await modelswitch.announce(pg_pool, bus) == 0
    assert bus.sent == ["model.switch"]
