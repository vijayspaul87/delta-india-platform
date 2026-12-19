"""Jarvis's deploy flow on a real database with a fake GitHub: a drafted change goes issue ->
Claude's branch -> pull request -> CI -> merge -> the deployer, one step per watcher tick, and
stops (with a plain reason) when Claude makes nothing, CI fails or the deploy fails."""

from datetime import UTC, datetime, timedelta

import pytest

from api.routes.deploy import queue_deploy
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.jarvis import codeflow as CF
from engine.jarvis import tools as T

HEAD, MERGED = "1" * 40, "9" * 40


class FakeGitHub:
    repo = "owner/repo"

    def __init__(self):
        self.issues: dict[int, dict] = {}
        self.comments: list[tuple[int, str]] = []
        self.branches: list[dict] = []
        self.busy, self.done = True, False
        self.prs: dict[int, dict] = {}
        self.ci_state = "pending"
        self.merged: list[tuple[int, str]] = []
        self.on_main: list[dict] = []  # commits on main (newest first)

    async def commits(self, since):
        return self.on_main

    async def create_issue(self, title, body):
        n = 40 + len(self.issues)
        self.issues[n] = {"title": title, "body": body, "state": "open"}
        return n

    async def comment(self, issue, body):
        self.comments.append((issue, body))

    async def close_issue(self, issue):
        self.issues[issue]["state"] = "closed"

    async def refs(self, issue):
        return self.branches

    async def runs_busy(self, since):
        return self.busy, self.done

    async def open_pr(self, branch, title, body):
        n = 100 + len(self.prs)
        self.prs[n] = {
            "state": "open",
            "merged": False,
            "head": {"sha": "a" * 40},
            "branch": branch,
            "title": title,
            "body": body,
        }
        return n, "a" * 40

    async def pr(self, number):
        return self.prs[number]

    async def files(self, number):
        return [
            {"file": "engine/x.py", "additions": 10, "deletions": 2},
            {"file": "CHANGELOG.md", "additions": 3, "deletions": 0},
        ]

    async def ci(self, sha):
        return self.ci_state

    async def merge(self, number, sha, title):
        self.merged.append((number, sha))
        self.prs[number] |= {"state": "closed", "merged": True}
        return MERGED

    async def aclose(self):
        pass


async def deploy_state(pool, *, ci="pending"):
    await pool.execute(
        "INSERT INTO deploy_state (id, head, origin_main, pending, recent, require_ci, checked_at)"
        " VALUES (1, $1, $2, $3::jsonb, $4::jsonb, true, now()) ON CONFLICT (id) DO UPDATE SET"
        " head = EXCLUDED.head, pending = EXCLUDED.pending, recent = EXCLUDED.recent,"
        " checked_at = now()",
        HEAD, MERGED,
        jsonx.dumps([{"sha": MERGED, "subject": "x", "ci": ci}]).decode(),
        jsonx.dumps([{"sha": HEAD, "subject": "now"}]).decode(),
    )  # fmt: skip


async def row(pool, cid):
    return await pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)


async def test_draft_refuses_forbidden_full_and_duplicate(pg_pool):
    cid, msg = await CF.create(
        pg_pool,
        "agent:jarvis",
        "Withdraw button",
        "Add a button that withdraws USDT to my bank account.",
    )
    assert cid is None and msg.startswith('Refused: "Withdraw"')
    cid, msg = await CF.create(pg_pool, "agent:jarvis", "Edit", "read the API secret from .env")
    assert cid is None and "Refused" in msg
    cid, msg = await CF.create(pg_pool, "agent:jarvis", "x", "too short")
    assert cid is None and "title" in msg
    ids = []
    for i in range(CF.MAX_OPEN):
        cid, msg = await CF.create(
            pg_pool,
            "agent:jarvis",
            f"Change number {i}",
            "Show the gold session hours on the chart header.",
        )
        ids.append(cid)
        assert cid and "nothing changes until they do" in msg
    cid, msg = await CF.create(pg_pool, "user:o", "Change number 9", "a" * 30)
    assert cid is None and "already in flight" in msg
    await pg_pool.execute(
        "UPDATE jarvis_code_changes SET status = 'rejected' WHERE id = $1", ids[0]
    )
    cid, msg = await CF.create(pg_pool, "user:o", "change NUMBER 1", "a" * 30)
    assert cid is None and msg == f"Already drafted (#{ids[1]})."


async def test_full_flow_issue_pr_ci_merge_deploy(pg_pool, bus):
    gh = FakeGitHub()
    await bus.ensure_group(ALERTS, "t")
    cid, _ = await CF.create(
        pg_pool,
        "agent:jarvis",
        "Gold session shading",
        "Shade the London and New York sessions on the XAUT chart.",
        "The chart shows two shaded bands a day.",
    )
    with pytest.raises(ValueError, match="only a change whose tests passed"):
        await CF.merge(pg_pool, bus, gh, cid, "user:o", False)
    n = await CF.send(pg_pool, bus, gh, cid, "user:o")
    body = gh.issues[n]["body"]
    assert body.startswith("@claude") and "Shade the London" in body
    assert "withdrawal endpoints" in body and "Done when" in body and "approved by o" in body
    r = await row(pg_pool, cid)
    assert r["status"] == "sent" and r["issue_number"] == n and r["sent_by"] == "user:o"
    with pytest.raises(ValueError, match="only a proposed"):
        await CF.send(pg_pool, bus, gh, cid, "user:o")

    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # Claude still working
    gh.branches = [
        {"ref": f"refs/heads/claude/issue-{n}0-x", "object": {"sha": "f" * 40}},
        {"ref": f"refs/heads/claude/issue-{n}-20261218", "object": {"sha": "a" * 40}},
    ]
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # branch, but the run is busy
    gh.busy = False
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 1
    r = await row(pg_pool, cid)
    assert r["status"] == "pr" and r["pr_number"] == 100
    assert r["branch"] == f"claude/issue-{n}-20261218" and r["ci"] == "pending"
    assert gh.prs[100]["body"].startswith(f"Closes #{n}")

    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # CI running
    gh.ci_state = "success"
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 1
    r = await row(pg_pool, cid)
    assert r["status"] == "ready" and r["message"].startswith("Tests passed. 2 files (+13 -2)")
    msgs = await bus.read_group("t", "c", [ALERTS], count=50, block_ms=10)
    ready = [d for _, _, k, d in msgs if k == "jarvis.code"]
    assert ready[-1]["title"] == "Change ready: Gold session shading"

    sha = await CF.merge(pg_pool, bus, gh, cid, "user:o", True)
    assert sha == MERGED and gh.merged == [(100, "a" * 40)]
    r = await row(pg_pool, cid)
    assert r["status"] == "merged" and r["when_flat"] and r["merged_by"] == "user:o"

    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # deployer has not reported
    await deploy_state(pg_pool, ci="pending")
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # CI on main still running
    await deploy_state(pg_pool, ci="success")
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 1
    r = await row(pg_pool, cid)
    d = await pg_pool.fetchrow("SELECT * FROM deploy_requests WHERE id = $1", r["deploy_id"])
    assert r["status"] == "deploying" and "once no position is open" in r["message"]
    assert d["target"] == MERGED and d["when_flat"] and d["requested_by"] == "user:o"

    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0
    await pg_pool.execute("UPDATE deploy_requests SET status = 'done', message = 'running 9999999'"
                          " WHERE id = $1", d["id"])  # fmt: skip
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 1
    r = await row(pg_pool, cid)
    assert r["status"] == "deployed" and gh.issues[n]["state"] == "closed"


async def test_no_change_ci_failure_and_failed_deploy(pg_pool, bus):
    gh = FakeGitHub()
    now = datetime.now(UTC)
    a, _ = await CF.create(pg_pool, "user:o", "Nothing to do", "Make the thing better somehow.")
    await CF.send(pg_pool, bus, gh, a, "user:o")
    gh.busy, gh.done = False, True
    assert await CF.tick(pg_pool, bus, gh, queue_deploy, now) == 0  # just finished: wait a bit
    assert await CF.tick(pg_pool, bus, gh, queue_deploy, now + timedelta(minutes=5)) == 1
    r = await row(pg_pool, a)
    assert r["status"] == "failed" and "finished without a change" in r["message"]

    b, _ = await CF.create(pg_pool, "user:o", "Breaks the tests", "Change the risk rounding a bit.")
    n = await CF.send(pg_pool, bus, gh, b, "user:o")
    gh.branches = [{"ref": f"refs/heads/claude/issue-{n}-1", "object": {"sha": "a" * 40}}]
    await CF.tick(pg_pool, bus, gh, queue_deploy)
    gh.ci_state = "failure"
    await CF.tick(pg_pool, bus, gh, queue_deploy)
    r = await row(pg_pool, b)
    assert r["status"] == "ci_failed" and "@claude" in r["message"]
    assert await CF.tick(pg_pool, bus, gh, queue_deploy) == 0  # waits for a fix
    gh.prs[r["pr_number"]]["head"]["sha"] = "b" * 40  # Claude pushed a fix
    gh.ci_state = "success"
    await CF.tick(pg_pool, bus, gh, queue_deploy)
    r = await row(pg_pool, b)
    assert r["status"] == "ready" and r["head_sha"] == "b" * 40
    gh.prs[r["pr_number"]]["head"]["sha"] = "c" * 40  # pushed again after the tests
    with pytest.raises(ValueError, match="being tested again"):
        await CF.merge(pg_pool, bus, gh, b, "user:o", False)
    assert (await row(pg_pool, b))["status"] == "pr" and gh.merged == []
    await CF.tick(pg_pool, bus, gh, queue_deploy)
    await CF.merge(pg_pool, bus, gh, b, "user:o", False)
    await deploy_state(pg_pool, ci="failure")
    await CF.tick(pg_pool, bus, gh, queue_deploy)
    r = await row(pg_pool, b)
    assert r["status"] == "deploy_failed" and "CI failed on main" in r["message"]


async def test_jarvis_tool_drafts_and_alerts(pg_pool, bus):
    await bus.ensure_group(ALERTS, "t")
    c = T.Ctx(pool=pg_pool, bus=bus, task_id=None, actor="jarvis")
    tier, out, ok = await T.run_tool(
        c,
        "request_code_change",
        {"title": "Spoken fills", "what": "Say each fill aloud on the Jarvis screen."},
    )
    assert tier == "propose" and ok and out.startswith("Drafted change #")
    r = await pg_pool.fetchrow("SELECT * FROM jarvis_code_changes")
    assert r["created_by"] == "agent:jarvis" and r["status"] == "proposed"
    msgs = await bus.read_group("t", "c", [ALERTS], count=50, block_ms=10)
    assert any(k == "jarvis.code" and "Spoken fills" in d["title"] for _, _, k, d in msgs)
    _, out, _ = await T.run_tool(
        c,
        "request_code_change",
        {"title": "Withdrawals", "what": "Let Jarvis withdraw profits every Friday."},
    )
    assert out.startswith("Refused")


def test_trailers_name_changes_and_ideas():
    msg = "Bounce filter\n\nJarvis-Change: #4\nJarvis-Ideas: #1-#3, 7\nCo-Authored-By: x"
    assert CF.trailers(msg) == ({4}, {1, 2, 3, 7})
    assert CF.trailers("Fix #12 in the chart") == (set(), set())  # only the trailer lines


async def test_a_change_built_by_a_claude_session_is_closed_not_sent_twice(pg_pool, bus):
    gh = FakeGitHub()
    CF._scanned.clear()
    a, _ = await CF.create(pg_pool, "agent:jarvis", "Bounce filter for shorts",
                           "Block new shorts while price bounces in a 4h downtrend.")  # fmt: skip
    b, _ = await CF.create(pg_pool, "agent:jarvis", "Build it button on ideas",
                           "One click turns an idea into a code change draft.")  # fmt: skip
    c, _ = await CF.create(pg_pool, "agent:jarvis", "Gold session hours on the chart",
                           "Show the gold session hours on the chart header.")  # fmt: skip
    await CF.send(pg_pool, bus, gh, b, "user:o")  # b already went to Claude on GitHub
    idea = await pg_pool.fetchval(
        "INSERT INTO jarvis_ideas (title, why) VALUES ('Side cooldown', 'x') RETURNING id"
    )
    gh.on_main = [{"sha": "abc1234" + "0" * 33, "commit": {"message":
                   f"Guards\n\nJarvis-Change: #{a}, #{b}\nJarvis-Idea: #{idea}\n"}}]  # fmt: skip
    now = datetime.now(UTC)
    assert await CF.tick(pg_pool, bus, gh, queue_deploy, now) >= 3
    assert (await row(pg_pool, a))["status"] == "built"
    assert (await row(pg_pool, a))["message"].startswith("built in abc1234 on main")
    rb = await row(pg_pool, b)
    assert rb["status"] == "built" and gh.issues[rb["issue_number"]]["state"] == "closed"
    assert any("Already built in abc1234" in t for _, t in gh.comments)
    assert (await row(pg_pool, c))["status"] == "proposed"  # not named: untouched
    assert await pg_pool.fetchval("SELECT status FROM jarvis_ideas WHERE id = $1", idea) == "done"
    # a built change cannot be sent any more
    with pytest.raises(ValueError):
        await CF.send(pg_pool, bus, gh, a, "user:o")
    # the next scan waits SCAN_EVERY (GitHub is not asked every poll)
    gh.on_main = []
    assert await CF.tick(pg_pool, bus, gh, queue_deploy, now + timedelta(minutes=1)) == 0
