"""Jarvis on the Claude plan: `claude -p` with Jarvis's own tools served by
engine/jarvis/mcpserver.py. A fake `claude` plays the MCP client: it starts the real server from
the config Jarvis wrote, lists the tools and calls them, then answers. Steps are logged, the
answer lands, the cost is $0, the plan's token and the API key stay out of the server, and the
owner's note / answer-now / round limit / cancel reach the thought."""

import json
import stat
import sys

from engine.common import claudecli
from engine.common.config import Settings
from engine.jarvis import engine as E
from engine.jarvis import mcpserver
from engine.jarvis import tools as T
from engine.tests.integration.conftest import PG_DSN, REDIS_URL, _dsn_with_db

FAKE = r"""#!PY
import json, os, subprocess, sys
a = sys.argv[1:]
prompt = sys.stdin.read()
cfg = json.load(open(a[a.index("--mcp-config") + 1]))["mcpServers"]["jarvis"]
srv = subprocess.Popen([cfg["command"], *cfg["args"]], env=cfg["env"], stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE, text=True)
def rpc(i, method, params=None):
    srv.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method,
                                "params": params or {}}) + "\n")
    srv.stdin.flush()
    return json.loads(srv.stdout.readline())
init = rpc(1, "initialize", {"protocolVersion": "2025-06-18"})
srv.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
names = [t["name"] for t in rpc(2, "tools/list")["result"]["tools"]]
health = rpc(3, "tools/call", {"name": "health", "arguments": {}})["result"]
srv.stdin.close(); srv.wait()
open(os.environ["HOME"] + "/seen.json", "w").write(json.dumps({
    "args": a, "prompt": prompt, "names": names, "init": init, "health": health,
    "server_env": sorted(cfg["env"]), "claude_env": sorted(os.environ)}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "All fine. " + health["content"][0]["text"].splitlines()[0],
                  "usage": {"input_tokens": 5000, "output_tokens": 400},
                  "modelUsage": {"claude-sonnet-5-5": {}}}))
"""


async def test_a_thought_through_claude_p_with_jarvis_tools(pg_pool, bus, tmp_path, monkeypatch):
    p = tmp_path / "claude"
    p.write_text(FAKE.replace("#!PY", "#!" + sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    home = tmp_path / "home"
    monkeypatch.setattr(claudecli, "HOME", str(home))
    db = await pg_pool.fetchval("SELECT current_database()")
    monkeypatch.setenv("POSTGRES_DSN", _dsn_with_db(PG_DSN, db))
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-for-the-server")
    s = Settings(claude_code_oauth_token="oat-x", claude_cli_path=str(p), anthropic_api_key="")
    tid = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="You asked: ok?",
                              prompt="Is everything ok?", model="claude-sonnet-5-5")  # fmt: skip
    await pg_pool.execute("UPDATE jarvis_tasks SET steer = 'be brief' WHERE id = $1", tid)
    assert await E.Thinker(s, pg_pool, bus).work(tid) == "done"
    t = await pg_pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
    assert t["answer"].startswith("All fine. Kill switch: off") and float(t["cost_usd"]) == 0
    assert t["rounds"] == 1 and t["input_tokens"] == 5000 and t["steer"] is None
    steps = await pg_pool.fetch("SELECT kind, detail FROM jarvis_steps WHERE task_id = $1", tid)
    assert [r["kind"] for r in steps] == ["trigger", "tool", "answer"]
    seen = json.loads((home / "seen.json").read_text())
    a = seen["args"]
    assert a[a.index("--allowedTools") + 1] == "mcp__jarvis" and "--strict-mcp-config" in a
    assert a[a.index("--tools") + 1] == "" and a[a.index("--effort") + 1] == "low"
    assert seen["prompt"].endswith("Is everything ok?\n\nOwner's note: be brief")
    assert set(seen["names"]) == set(T.BY_NAME) and seen["health"]["isError"] is False
    assert seen["init"]["result"]["serverInfo"]["name"] == "jarvis"
    # the server gets the database, never a Claude credential; claude gets no API key
    assert "POSTGRES_DSN" in seen["server_env"]
    assert "ANTHROPIC_API_KEY" not in seen["server_env"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in seen["server_env"]
    assert "ANTHROPIC_API_KEY" not in seen["claude_env"]
    assert not list(home.glob("jarvis-*.json"))  # the config with the DSN is gone


async def test_the_owner_reaches_a_running_thought(pg_pool, bus):
    tid = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="q", prompt="q",
                              model="claude-sonnet-5-5")  # fmt: skip
    ses = mcpserver.Session(T.Ctx(pg_pool, bus, tid, settings=Settings()), max_rounds=2)
    await ses.start()
    await pg_pool.execute("UPDATE jarvis_tasks SET steer = 'check gold too' WHERE id = $1", tid)
    out, ok = await ses.call("health", {})
    assert ok and out.endswith("Owner's note: check gold too")
    out, ok = await ses.call("no_such_tool", {})
    assert not ok and "No tool called no_such_tool" in out
    out, ok = await ses.call("health", {})
    assert not ok and out.startswith("Tool limit 2 reached")
    await pg_pool.execute("UPDATE jarvis_tasks SET finish = true WHERE id = $1", tid)
    assert (await ses.call("health", {}))[0].startswith("The owner asked for the answer now")
    await pg_pool.execute("UPDATE jarvis_tasks SET status = 'cancelled' WHERE id = $1", tid)
    assert (await ses.call("health", {}))[0].startswith("The owner cancelled")
    kinds = [r["kind"] for r in await pg_pool.fetch(
        "SELECT kind FROM jarvis_steps WHERE task_id = $1 ORDER BY id", tid)]  # fmt: skip
    assert kinds == ["trigger", "tool", "think", "error"]
    # the protocol bits that need no database
    assert await mcpserver.handle(ses, {"jsonrpc": "2.0", "method": "x"}) is None
    err = await mcpserver.handle(ses, {"jsonrpc": "2.0", "id": 9, "method": "resources/list"})
    assert err["error"]["code"] == -32601
