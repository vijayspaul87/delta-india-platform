"""Deploy flow helpers and the GitHub client's requests (no network: httpx MockTransport)."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from engine.jarvis import codeflow as CF


def test_refused_words():
    assert CF.refused("Add a withdrawal page") is not None
    assert CF.refused("store the API_SECRET in the db") is not None
    assert CF.refused("set DELTA_ALLOW_PRODUCTION=true") is not None
    assert CF.refused("edit .env for me") is not None
    assert CF.refused("Shade the gold sessions", None, "two bands a day") is None
    assert CF.refused("Show the environment name on the header") is None


def test_branch_for_picks_this_issue_only():
    refs = [
        {"ref": "refs/heads/claude/issue-12-20261201", "object": {"sha": "a"}},
        {"ref": "refs/heads/claude/issue-123-20261201", "object": {"sha": "b"}},
        {"ref": "refs/heads/claude/issue-12-20261218", "object": {"sha": "c"}},
    ]
    assert CF.branch_for(12, refs) == ("claude/issue-12-20261218", "c")
    assert CF.branch_for(123, refs) == ("claude/issue-123-20261201", "b")
    assert CF.branch_for(1, refs) is None
    assert CF.branch_for(7, [{"ref": "refs/heads/issue-7", "object": {"sha": "d"}}]) == (
        "issue-7", "d")  # fmt: skip


def test_issue_body_and_files_summary():
    row = {"id": 5, "title": "T", "request": "Do X because Y.", "acceptance": "",
           "created_by": "agent:jarvis", "sent_by": "user:owner"}  # fmt: skip
    body = CF.issue_body(row)
    assert body.startswith("@claude") and "Do X because Y." in body and "Done when" not in body
    assert "asked by jarvis, approved by owner" in body and "Do not merge" in body
    files = [{"file": f"f{i}.py", "additions": 2, "deletions": 1} for i in range(10)]
    assert CF.files_summary(files, 2) == "10 files (+20 -10): f0.py, f1.py +8 more"
    assert CF.files_summary([]) == "no files"


def test_github_off_without_token_or_repo():
    class S:
        jarvis_github_token = ""
        jarvis_github_repo = "o/r"

    assert CF.github(S()) is None
    S.jarvis_github_token, S.jarvis_github_repo = "t", "not a repo"
    assert CF.github(S()) is None


async def test_github_client_requests():
    seen: list[tuple[str, str, dict | None]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        seen.append((req.method, req.url.path, body))
        p = req.url.path.removeprefix("/repos/o/r")
        if p == "/issues":
            return httpx.Response(201, json={"number": 7})
        if p.startswith("/git/matching-refs/heads/claude/issue-7"):
            return httpx.Response(200, json=[{"ref": "refs/heads/claude/issue-7-1",
                                              "object": {"sha": "s"}}])  # fmt: skip
        if p.startswith("/git/matching-refs/"):
            return httpx.Response(200, json=[])
        if p == "/actions/workflows/claude.yml/runs":
            return httpx.Response(200, json={"workflow_runs": [
                {"status": "completed", "created_at": "2026-12-18T10:00:00Z"}]})  # fmt: skip
        if p == "/pulls" and req.method == "GET":
            assert req.url.params["head"] == "o:claude/issue-7-1"
            return httpx.Response(200, json=[])
        if p == "/pulls":
            return httpx.Response(201, json={"number": 9, "head": {"sha": "h"}})
        if p == "/commits/h/check-runs":
            return httpx.Response(200, json={"check_runs": [
                {"status": "completed", "conclusion": "success"},
                {"status": "completed", "conclusion": "skipped"}]})  # fmt: skip
        if p == "/pulls/9/merge":
            return httpx.Response(405, json={"message": "Head branch was modified"})
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.AsyncClient(base_url=CF.API, transport=httpx.MockTransport(handler))
    gh = CF.GitHub("t", "o/r", client)
    assert await gh.create_issue("Jarvis: T", "@claude ...") == 7
    assert seen[-1] == ("POST", "/repos/o/r/issues", {"title": "Jarvis: T", "body": "@claude ..."})
    assert CF.branch_for(7, await gh.refs(7)) == ("claude/issue-7-1", "s")
    since = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    assert await gh.runs_busy(since) == (False, True)
    assert await gh.open_pr("claude/issue-7-1", "Jarvis: T", "Closes #7") == (9, "h")
    assert seen[-1][2] == {"title": "Jarvis: T", "head": "claude/issue-7-1", "base": "main",
                           "body": "Closes #7"}  # fmt: skip
    assert await gh.ci("h") == "success"
    with pytest.raises(CF.GitHubError, match="405: Head branch was modified"):
        await gh.merge(9, "h", "T")
    assert seen[-1] == ("PUT", "/repos/o/r/pulls/9/merge",
                        {"merge_method": "squash", "sha": "h", "commit_title": "T"})  # fmt: skip
    await gh.aclose()
