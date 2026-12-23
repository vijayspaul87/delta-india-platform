"""The Claude plan through `claude -p` (engine/common/claudecli.py), against a fake `claude`
script: the flags, a clean environment (never the API key), JSON answers, $0 cost, errors,
and the API as backup."""

import json
import os
import stat
import sys
from types import SimpleNamespace

import pytest

from engine.common import claudecli
from engine.common.config import Settings
from engine.jarvis.engine import cost

FAKE = r"""#!PY
import json, os, sys
a = sys.argv[1:]
prompt = sys.stdin.read()
open(os.environ["HOME"] + "/call.json", "w").write(json.dumps(
    {"args": a, "prompt": prompt, "env": dict(os.environ), "cwd": os.getcwd()}))
mode = open(os.path.dirname(sys.argv[0]) + "/mode").read().strip()
if mode == "crash":
    sys.stderr.write("boom"); sys.exit(3)
out = {"type": "result", "subtype": "success", "is_error": False, "result": "plain answer",
       "usage": {"input_tokens": 1200, "output_tokens": 300},
       "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01}}, "total_cost_usd": 0.01}
if mode == "limit":
    out.update(is_error=True, result="You've hit your session limit")
if "--json-schema" in a:
    out["structured_output"] = {"grade": "B", "verdict": "fine"}
if "stream-json" in a:  # what Claude Code streams: init, the plan's usage, the result
    print(json.dumps({"type": "system", "subtype": "init", "model": "x"}))
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.23,
        "resetsAt": 4102444800}}))
print(json.dumps(out))
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    p = tmp_path / "claude"
    p.write_text(FAKE.replace("#!PY", "#!" + sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "mode").write_text("ok")
    monkeypatch.setattr(claudecli, "HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-must-not-leak")
    monkeypatch.setenv("DELTA_TRADE_API_SECRET", "must-not-leak")

    def mode(m):
        (tmp_path / "mode").write_text(m)

    def call():
        return json.loads((tmp_path / "home" / "call.json").read_text())

    return SimpleNamespace(path=str(p), mode=mode, call=call)


def settings(fake, **kw):
    kw.setdefault("claude_code_oauth_token", "oat-test")
    kw.setdefault("anthropic_api_key", "")  # the fixture puts a key in the environment
    kw.setdefault("claude_cli_path", fake.path)
    return Settings(**kw)


def test_backend_choice():
    assert not claudecli.cli_on(Settings())
    assert not claudecli.ai_on(Settings())
    assert claudecli.cli_on(Settings(claude_code_oauth_token="t"))
    assert not claudecli.cli_on(Settings(claude_code_oauth_token="t", ai_backend="api"))
    assert claudecli.ai_on(Settings(anthropic_api_key="k"))
    assert claudecli.backend_text(Settings(claude_code_oauth_token="t", anthropic_api_key="k")) == (
        "Claude subscription (claude -p), API key as backup"
    )
    assert isinstance(claudecli.client(Settings(claude_code_oauth_token="t")), claudecli.CliClient)


async def test_a_json_answer_through_claude_p(fake):
    s = settings(fake)
    c = claudecli.client(s)
    r = await c.beta.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=8000,
        system="You review trades.",
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": {"type": "object"}},
        },
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": "<data>trade</data>"}],
    )
    assert r.stop_reason == "end_turn" and r.model == "claude-sonnet-5-5"
    assert json.loads(r.content[0].text) == {"grade": "B", "verdict": "fine"}
    assert cost(r.model, r.usage) == 0.0  # paid by the plan
    call = fake.call()
    a = call["args"]
    assert a[:5] == ["-p", "--output-format", "stream-json", "--verbose", "--model"]
    assert a[a.index("--system-prompt") + 1] == "You review trades."
    assert a[a.index("--tools") + 1] == "" and "--strict-mcp-config" in a
    assert a[a.index("--effort") + 1] == "low"
    assert json.loads(a[a.index("--json-schema") + 1]) == {"type": "object"}
    assert call["prompt"] == "<data>trade</data>"
    # a clean environment: the plan's token, nothing else secret; an empty folder
    env = call["env"]
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "oat-test"
    assert "ANTHROPIC_API_KEY" not in env and "DELTA_TRADE_API_SECRET" not in env
    assert env["DISABLE_TELEMETRY"] == "1" and env["HOME"] == claudecli.HOME
    assert call["cwd"] == os.path.join(claudecli.HOME, "work")


async def test_plain_text_and_the_non_beta_call(fake):
    r = await claudecli.client(settings(fake)).messages.create(
        model="claude-haiku-5-5",
        max_tokens=200,
        system="Translate.",
        thinking={"type": "disabled"},
        messages=[{"role": "user", "content": [{"type": "text", "text": "hello"}]}],
    )
    assert r.content[0].text == "plain answer"
    assert "--json-schema" not in fake.call()["args"] and fake.call()["prompt"] == "hello"


async def test_errors_are_plain_and_the_api_is_the_backup(fake):
    c = claudecli.client(settings(fake))
    fake.mode("limit")
    with pytest.raises(claudecli.CliError, match="session limit"):
        await c.messages.create(model="m", system="", messages=[{"role": "user", "content": "x"}])
    fake.mode("crash")
    with pytest.raises(claudecli.CliError, match=r"exit 3.*boom"):
        await c.messages.create(model="m", system="", messages=[{"role": "user", "content": "x"}])
    with pytest.raises(claudecli.CliError, match="not used for tool calls"):
        await c.messages.create(model="m", tools=[{}], messages=[])
    missing = claudecli.client(settings(fake, claude_cli_path="/nope/claude"))
    with pytest.raises(claudecli.CliError, match="not installed"):
        await missing.messages.create(model="m", messages=[{"role": "user", "content": "x"}])
    # with an API key but the fallback off (the default): a failed call stays an error, the API
    # is never called (no silent bill)
    strict = claudecli.client(settings(fake, anthropic_api_key="k"))
    fake.mode("limit")
    with pytest.raises(claudecli.CliError, match="session limit"):
        await strict.messages.create(
            model="m", system="", messages=[{"role": "user", "content": "x"}]
        )
    # switched on explicitly: a failed call goes to the API with the same request
    both = claudecli.client(settings(fake, anthropic_api_key="k", ai_cli_fallback_api=True))
    seen = []

    async def api_create(**kw):
        seen.append(kw)
        return "api answer"

    both.beta.messages.api = SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=api_create))
    )
    kw = {"model": "m", "system": "s", "messages": [{"role": "user", "content": "x"}]}
    assert await both.beta.messages.create(**kw) == "api answer" and seen == [kw]


def test_parse_refusal_and_missing_structured_output():
    out = json.dumps({"subtype": "success", "result": "", "stop_reason": "refusal"})
    assert claudecli.parse(out.encode(), "m", False).stop_reason == "refusal"
    with pytest.raises(claudecli.CliError, match="no structured answer"):
        claudecli.parse(json.dumps({"subtype": "success", "result": "x"}).encode(), "m", True)
    with pytest.raises(claudecli.CliError, match="no JSON"):
        claudecli.parse(b"not json", "m", False)
