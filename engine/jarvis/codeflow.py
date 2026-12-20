"""Jarvis's deploy flow: from "Jarvis, change X" to a tested change running on the server.

    Jarvis drafts (request_code_change tool) or the owner types a change
      -> the owner approves "Send to Claude" (step-up)
      -> the API opens a GitHub issue that mentions @claude; the claude.yml workflow runs
         Claude Code on GitHub's runners, which writes the change on a claude/ branch
      -> this watcher sees the branch once that run has finished and opens a pull request,
         which runs CI (ci.yml: ruff, mypy, pytest, web tests, browser tests, image)
      -> CI green: a "change ready" card with the files changed (app, voice, Mattermost)
      -> the owner's "Merge & deploy" (step-up, type DEPLOY): the API squash-merges exactly
         the commit CI tested, then waits for CI on main and queues the host deployer (which
         health-checks and rolls back by itself), optionally only when flat.

What Jarvis may do here: draft a request. Sending it to Claude, merging and deploying are the
owner's, behind step-up. The GitHub token (fine-grained, this repository only) lives only in
the API container (JARVIS_GITHUB_TOKEN); the Jarvis agent never holds it. Requests that touch
withdrawals or secrets are refused here and again by the workflow's instructions.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.scripts.deployer import ci_summary

log = logging.getLogger("jarvis.codeflow")

OPEN = ("proposed", "sent", "pr", "ready", "ci_failed", "merged", "deploying")
MAX_OPEN = 3  # changes in flight at once (proposed .. deploying)
NO_BRANCH_AFTER = timedelta(minutes=3)  # Claude's run finished and pushed nothing
GIVE_UP_AFTER = timedelta(hours=2)  # no branch at all this long after sending
WORKFLOW = "claude.yml"
API = "https://api.github.com"
# A Claude session that builds a Jarvis draft or build-list idea itself writes these lines in
# its commit message; the watcher then closes them here, so nothing is built twice.
TRAILER = re.compile(r"^Jarvis-(Change|Idea)s?:\s*(.+)$", re.I | re.M)
SCAN_EVERY = timedelta(minutes=5)
SCAN_BACK = timedelta(days=3)
OPEN_DRAFTS = ("proposed", "sent", "pr", "ready", "ci_failed")
# Never asked of Claude through this flow (PLAN.md §0): withdrawals, keys and secrets, and
# switching the default to production. The owner can still do those by hand, outside Jarvis.
FORBIDDEN = re.compile(
    r"withdraw|api[ _-]?secret|private[ _-]?key|secret[ _-]?key|\.env\b|delta_allow_production"
    r"|production by default|default to production",
    re.I,
)
RULES = """\
Rules (CLAUDE.md and PLAN.md §0 / §8 always apply; read docs/HANDOFF.md first):
- Testnet only by default; never make production the default.
- Never write code that enables or calls withdrawal endpoints.
- Never commit secrets; never print or log keys.
- Only the Execution agent holds the trade key or calls order endpoints; every order goes
  Risk -> Execution. The kill switch never needs step-up.
- Verify Delta API details in https://docs.delta.exchange; don't guess.
- Tests with every change; keep CHANGELOG.md current; update PLAN.md / docs when the design
  changes. Run only the checks for what you changed, once at the end (never the whole
  suite: CI runs it on the pull request).
- Commit on your claude/ branch only. Do not merge, and do not touch .github/workflows/.
The owner reviews the pull request, CI must pass, and only the owner merges and deploys."""


def refused(*texts: str | None) -> str | None:
    """Why this request may not go to Claude, or None."""
    m = FORBIDDEN.search(" ".join(t for t in texts if t))
    if m:
        return (f"Refused: \"{m.group(0)}\" - withdrawals, secrets and production defaults are"
                " never changed through Jarvis.")  # fmt: skip
    return None


def _ids(text: str) -> set[int]:
    out: set[int] = set()
    for a, b in re.findall(r"#?(\d+)(?:\s*-\s*#?(\d+))?", text):
        lo, hi = int(a), int(b or a)
        if 0 < lo <= hi and hi - lo < 50:
            out.update(range(lo, hi + 1))
    return out


def trailers(message: str) -> tuple[set[int], set[int]]:
    """(code change ids, idea ids) named in a commit message: "Jarvis-Change: #4",
    "Jarvis-Idea: #1-#7", "Jarvis-Ideas: 2, 5"."""
    changes: set[int] = set()
    ideas: set[int] = set()
    for kind, rest in TRAILER.findall(message):
        (changes if kind.lower() == "change" else ideas).update(_ids(rest))
    return changes, ideas


def issue_body(row: Any) -> str:
    acc = (row["acceptance"] or "").strip()
    who = row["created_by"].removeprefix("user:").removeprefix("agent:")
    return "\n\n".join(x for x in (
        "@claude please make this change to the platform.",
        f"Before you start: if `git log origin/main --grep 'Jarvis-Change: #{row['id']}'` finds"
        " a commit, or CHANGELOG.md (or docs/archive/CHANGELOG-*.md) already lists this, it is"
        " built: say so here and stop."
        f" Put `Jarvis-Change: #{row['id']}` in your commit message.",
        f"## What and why\n\n{row['request'].strip()}",
        f"## Done when\n\n{acc}" if acc else "",
        f"## {RULES}",
        f"_Jarvis change #{row['id']}, asked by {who}, approved by "
        f"{(row['sent_by'] or '').removeprefix('user:')}. Sent from TradeArena._",
    ) if x)  # fmt: skip


def branch_for(issue: int, refs: list[dict[str, Any]]) -> tuple[str, str] | None:
    """(branch, sha) of Claude's branch for this issue: claude/issue-<n>-<time> or
    claude/issue-<n> (and issue-<n> in prompt mode); the newest name wins."""
    pat = re.compile(rf"^refs/heads/(?:claude/)?issue-{issue}(?:-.+)?$")
    found = sorted((r["ref"], r["object"]["sha"]) for r in refs if pat.match(r.get("ref", "")))
    if not found:
        return None
    ref, sha = found[-1]
    return ref.removeprefix("refs/heads/"), sha


def files_summary(files: list[dict[str, Any]], n: int = 8) -> str:
    if not files:
        return "no files"
    add = sum(int(f.get("additions") or 0) for f in files)
    rem = sum(int(f.get("deletions") or 0) for f in files)
    names = ", ".join(f["file"] for f in files[:n]) + (f" +{len(files) - n} more"
                                                       if len(files) > n else "")  # fmt: skip
    return f"{len(files)} files (+{add} -{rem}): {names}"


class GitHubError(Exception):
    pass


class GitHub:
    """The few GitHub REST calls the flow needs (docs.github.com/rest). One repository."""

    def __init__(self, token: str, repo: str, client: httpx.AsyncClient | None = None) -> None:
        self.repo = repo
        self.http = client or httpx.AsyncClient(
            base_url=API,
            timeout=20,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "tradearena-jarvis",
            },
        )

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        r = await self.http.request(method, f"/repos/{self.repo}{path}", **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("message") or r.text
            except ValueError:
                msg = r.text
            raise GitHubError(f"GitHub {r.status_code}: {str(msg)[:200]}")
        return r.json() if r.content else None

    async def create_issue(self, title: str, body: str) -> int:
        return int((await self._call("POST", "/issues", json={"title": title, "body": body}))[
            "number"])  # fmt: skip

    async def comment(self, issue: int, body: str) -> None:
        await self._call("POST", f"/issues/{issue}/comments", json={"body": body})

    async def close_issue(self, issue: int) -> None:
        await self._call("PATCH", f"/issues/{issue}", json={"state": "closed"})

    async def commits(self, since: datetime) -> list[dict[str, Any]]:
        """Commits on the default branch since `since` (newest first, up to 100)."""
        return list(await self._call("GET", "/commits", params={
            "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "per_page": 100}) or [])  # fmt: skip

    async def refs(self, issue: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for prefix in (f"claude/issue-{issue}", f"issue-{issue}"):
            out += await self._call("GET", f"/git/matching-refs/heads/{prefix}") or []
        return out

    async def runs_busy(self, since: datetime) -> tuple[bool, bool]:
        """(a claude.yml run is queued or running, a run started since `since` finished)."""
        data = await self._call("GET", f"/actions/workflows/{WORKFLOW}/runs",
                                params={"per_page": 20})  # fmt: skip
        busy = done = False
        for run in data.get("workflow_runs") or []:
            if run.get("status") != "completed":
                busy = True
            elif datetime.fromisoformat(run["created_at"].replace("Z", "+00:00")) >= since:
                done = True
        return busy, done

    async def open_pr(self, branch: str, title: str, body: str) -> tuple[int, str]:
        owner = self.repo.split("/")[0]
        old = await self._call("GET", "/pulls", params={"head": f"{owner}:{branch}",
                                                         "state": "open"})  # fmt: skip
        if old:
            return int(old[0]["number"]), str(old[0]["head"]["sha"])
        pr = await self._call("POST", "/pulls", json={
            "title": title, "head": branch, "base": "main", "body": body})  # fmt: skip
        return int(pr["number"]), str(pr["head"]["sha"])

    async def pr(self, number: int) -> dict[str, Any]:
        return dict(await self._call("GET", f"/pulls/{number}"))

    async def files(self, number: int) -> list[dict[str, Any]]:
        fs = await self._call("GET", f"/pulls/{number}/files", params={"per_page": 100})
        return [{"file": f["filename"], "additions": f.get("additions", 0),
                 "deletions": f.get("deletions", 0)} for f in fs or []]  # fmt: skip

    async def ci(self, sha: str) -> str:
        data = await self._call("GET", f"/commits/{sha}/check-runs", params={"per_page": 100})
        return ci_summary(data.get("check_runs") or [])

    async def merge(self, number: int, sha: str, title: str) -> str:
        """Squash-merge exactly `sha` (GitHub refuses if the branch moved since CI ran)."""
        out = await self._call("PUT", f"/pulls/{number}/merge", json={
            "merge_method": "squash", "sha": sha, "commit_title": title})  # fmt: skip
        if not out.get("merged"):
            raise GitHubError(str(out.get("message") or "not merged"))
        return str(out["sha"])


def github(settings: Any) -> GitHub | None:
    """The client when the owner set it up (docs/SERVER_RUNBOOK.md, "Jarvis deploy flow")."""
    token = getattr(settings, "jarvis_github_token", "")
    repo = getattr(settings, "jarvis_github_repo", "")
    if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        return None
    return GitHub(token, repo)


# ------------------------------------------------------------------ the store


async def create(
    pool: Any, by: str, title: str, request: str, acceptance: str | None = None, *,
    task_id: int | None = None, idea_id: int | None = None,
) -> tuple[int | None, str]:  # fmt: skip
    """A proposed change: (id, message). Nothing leaves the server until the owner sends it."""
    title, request = title.strip()[:120], request.strip()[:4000]
    acceptance = (acceptance or "").strip()[:1500] or None
    if len(title) < 5 or len(request) < 20:
        return None, "Refused: a change needs a short title and what to change and why."
    why = refused(title, request, acceptance)
    if why:
        return None, why
    if await pool.fetchval("SELECT count(*) FROM jarvis_code_changes WHERE status = ANY($1)",
                           list(OPEN)) >= MAX_OPEN:  # fmt: skip
        return None, f"Not drafted: {MAX_OPEN} changes are already in flight; finish those first."
    dup = await pool.fetchval(
        "SELECT id FROM jarvis_code_changes WHERE status = ANY($1) AND lower(title) = lower($2)",
        list(OPEN), title,
    )  # fmt: skip
    if dup is not None:
        return None, f"Already drafted (#{dup})."
    cid = await pool.fetchval(
        "INSERT INTO jarvis_code_changes (created_by, task_id, idea_id, title, request,"
        " acceptance, message) VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id",
        by, task_id, idea_id, title, request, acceptance,
        "Waiting for the owner to send it to Claude.",
    )  # fmt: skip
    return int(cid), (f"Drafted change #{cid}: {title}. The owner sends it to Claude Code from"
                      " the Jarvis screen; nothing changes until they do.")  # fmt: skip


IDEAS_MAX = 10
DROPPED = ("rejected", "cancelled", "failed")


async def from_ideas(pool: Any, by: str, ids: list[int]) -> tuple[int | None, str]:
    """The picked build-list ideas as ONE proposed change (drafted, not sent): each idea with
    its reason and evidence. The ideas leave the list (status 'sent') until the change is
    dropped."""
    rows = await pool.fetch(
        "SELECT * FROM jarvis_ideas WHERE id = ANY($1) AND status = 'open' ORDER BY id", ids
    )
    if not rows:
        return None, "None of those ideas is on the build list any more."
    if len(rows) == 1:
        title = rows[0]["title"]
        request = f"{rows[0]['why']}"
    else:
        title = f"Build list: {rows[0]['title']} (+{len(rows) - 1} more)"
        request = "Make these build-list items together, as one change:"
    items = []
    for n, r in enumerate(rows, start=1):
        ev = f" Evidence: {r['evidence']}" if r["evidence"] else ""
        items.append(f"{n}. {r['title']}: {r['why']}{ev}" if len(rows) > 1 else ev.strip())
    request = "\n\n".join([request, *[i for i in items if i]])
    if len(request) > 4000:
        request = request[:3990].rsplit("\n", 1)[0] + "\n(cut)"
    acceptance = "; ".join(f"{r['title']} is done" for r in rows)
    cid, msg = await create(pool, by, title, request, acceptance, idea_id=rows[0]["id"])
    if cid is not None:
        await pool.execute(
            "UPDATE jarvis_ideas SET status = 'sent', code_change_id = $2, decided_by = $3,"
            " decided_at = now() WHERE id = ANY($1)",
            [r["id"] for r in rows], cid, by,
        )  # fmt: skip
    return cid, msg


async def reopen_ideas(pool: Any, cid: int) -> None:
    """A dropped change puts its ideas back on the build list."""
    await pool.execute(
        "UPDATE jarvis_ideas SET status = 'open', code_change_id = NULL WHERE code_change_id = $1"
        " AND status = 'sent'",
        cid,
    )


async def set_status(pool: Any, cid: int, old: str | tuple[str, ...], new: str, message: str,
                     **cols: Any) -> bool:  # fmt: skip
    """Move one change from `old` to `new` (only if it is still `old`). A change dropped
    (rejected, cancelled, not made) puts its build-list ideas back."""
    olds = [old] if isinstance(old, str) else list(old)
    sets = "".join(f", {k} = ${i}" for i, k in enumerate(cols, start=5))
    n = await pool.fetchval(
        f"WITH u AS (UPDATE jarvis_code_changes SET status = $3, message = $4,"  # noqa: S608
        f" updated_at = now(){sets} WHERE id = $1 AND status = ANY($2) RETURNING 1)"
        " SELECT count(*) FROM u",
        cid, olds, new, message, *[jsonx.dumps(v).decode() if k == "files" else v
                                   for k, v in cols.items()],
    )  # fmt: skip
    if n and new in DROPPED:
        await reopen_ideas(pool, cid)
    return bool(n)


async def alert(bus: Any, row: Any, title: str, note: str, severity: str = "info") -> None:
    if bus is None:
        return
    await bus.publish_json(ALERTS, "jarvis.code", {
        "severity": severity, "agent": f"jarvis:code:{row['id']}", "title": title,
        "note": note, "change": row["id"], "pr": row["pr_number"]})  # fmt: skip


# ------------------------------------------------------------------ owner actions (API)


async def send(pool: Any, bus: Any, gh: GitHub, cid: int, by: str) -> int:
    """Open the issue for Claude. The caller has checked step-up."""
    row = await pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)
    if row is None or row["status"] != "proposed":
        raise ValueError("only a proposed change can be sent")
    why = refused(row["title"], row["request"], row["acceptance"])
    if why:
        raise ValueError(why)
    row = dict(row) | {"sent_by": by}
    number = await gh.create_issue(f"Jarvis: {row['title']}", issue_body(row))
    await set_status(pool, cid, "proposed", "sent",
                     f"Claude Code is working on it (issue #{number}).",
                     sent_by=by, sent_at=datetime.now(UTC), issue_number=number)  # fmt: skip
    return number


async def merge(pool: Any, bus: Any, gh: GitHub, cid: int, by: str, when_flat: bool) -> str:
    """Squash-merge the tested commit; the watcher deploys once main's CI is green."""
    row = await pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)
    if row is None or row["status"] != "ready":
        raise ValueError("only a change whose tests passed can be merged")
    pr = await gh.pr(row["pr_number"])
    if pr.get("state") != "open":
        raise ValueError(f"pull request #{row['pr_number']} is {pr.get('state')}")
    if pr["head"]["sha"] != row["head_sha"]:  # new commits since CI passed: test them first
        await set_status(pool, cid, "ready", "pr", "New commits on the branch; testing again.",
                         head_sha=pr["head"]["sha"], ci="pending")  # fmt: skip
        raise ValueError("the branch changed since its tests passed; it is being tested again")
    sha = await gh.merge(row["pr_number"], row["head_sha"],
                         f"{row['title']} (Jarvis #{cid}, PR #{row['pr_number']})")  # fmt: skip
    await set_status(pool, cid, "ready", "merged",
                     "Merged; deploys once CI on main passes.",
                     merged_by=by, merge_sha=sha, when_flat=when_flat)  # fmt: skip
    return sha


# ------------------------------------------------------------------ the watcher


async def _deploy_state(pool: Any) -> dict[str, Any] | None:
    st = await pool.fetchrow("SELECT * FROM deploy_state WHERE id = 1")
    if st is None:
        return None

    def j(v: Any) -> Any:
        return jsonx.loads(v) if isinstance(v, str | bytes) else v

    return {"head": st["head"], "pending": j(st["pending"]) or [],
            "recent": j(st["recent"]) or [], "require_ci": st["require_ci"]}  # fmt: skip


async def step(pool: Any, bus: Any, gh: GitHub | None, row: Any, queue: Any,
               now: datetime) -> str | None:  # fmt: skip
    """Advance one change by what GitHub / the deployer show now; the new status or None."""
    cid, st = row["id"], row["status"]
    if st == "sent" and gh is not None:
        found = branch_for(row["issue_number"], await gh.refs(row["issue_number"]))
        busy, done = await gh.runs_busy(row["sent_at"])
        if found and not busy:
            branch, _ = found
            body = (f"Closes #{row['issue_number']}\n\n{row['request'][:2000]}\n\n"
                    f"_Jarvis change #{cid}. CI must pass; the owner merges and deploys from"
                    " TradeArena._")  # fmt: skip
            number, sha = await gh.open_pr(branch, f"Jarvis: {row['title']}", body)
            await set_status(
                pool,
                cid,
                st,
                "pr",
                f"Pull request #{number}; CI is running.",
                branch=branch,
                pr_number=number,
                head_sha=sha,
                ci="pending",
            )
            return "pr"
        waited = now - row["sent_at"]
        if not found and not busy and ((done and waited > NO_BRANCH_AFTER)
                                       or waited > GIVE_UP_AFTER):  # fmt: skip
            msg = (f"Claude Code finished without a change: read issue #{row['issue_number']}"
                   " (it may have asked a question; answer there with @claude).")  # fmt: skip
            await set_status(pool, cid, st, "failed", msg)
            await alert(bus, row, f"Change #{cid} not made", msg, "important")
            return "failed"
        return None
    if st in ("pr", "ci_failed") and gh is not None:
        pr = await gh.pr(row["pr_number"])
        if pr.get("merged"):
            await set_status(pool, cid, st, "cancelled", "Merged on GitHub by hand; not tracked.")
            return "cancelled"
        if pr.get("state") == "closed":
            await set_status(pool, cid, st, "cancelled", "The pull request was closed.")
            return "cancelled"
        sha = pr["head"]["sha"]
        ci = await gh.ci(sha)
        if st == "ci_failed" and sha == row["head_sha"]:
            return None  # waiting for a fix (comment @claude on the PR) or the owner
        if ci == "success":
            files = await gh.files(row["pr_number"])
            msg = f"Tests passed. {files_summary(files)}"
            await set_status(pool, cid, st, "ready", msg, head_sha=sha, ci=ci, files=files)
            await alert(bus, dict(row) | {"pr_number": row["pr_number"]},
                        f"Change ready: {row['title']}",
                        f"PR #{row['pr_number']}: {msg}. Merge & deploy from the Jarvis screen.",
                        "important")  # fmt: skip
            return "ready"
        if ci == "failure":
            msg = (f"CI failed on PR #{row['pr_number']}. Ask Claude to fix it with an @claude"
                   " comment on the pull request, or cancel.")  # fmt: skip
            await set_status(pool, cid, st, "ci_failed", msg, head_sha=sha, ci=ci)
            await alert(bus, row, f"Change #{cid}: tests failed", msg, "important")
            return "ci_failed"
        if sha != row["head_sha"]:
            await set_status(pool, cid, st, "pr", "New commits; CI is running.", head_sha=sha,
                             ci="pending")  # fmt: skip
        return None
    if st == "merged":
        state = await _deploy_state(pool)
        if state is None:
            return None
        sha = row["merge_sha"]
        if state["head"] == sha or any(x.get("sha") == sha for x in state["recent"]):
            await set_status(pool, cid, st, "deployed", "Already running on the server.")
            return "deployed"
        found = next((x for x in state["pending"] if x.get("sha") == sha), None)
        if found is None:
            return None  # the deployer has not fetched it yet
        ci = found.get("ci")
        if ci == "failure":
            msg = "CI failed on main after the merge: not deployed. Check GitHub Actions."
            await set_status(pool, cid, st, "deploy_failed", msg)
            await alert(bus, row, f"Change #{cid} not deployed", msg, "important")
            return "deploy_failed"
        if state["require_ci"] and ci != "success":
            return None
        try:
            rid = await queue(pool, bus, "deploy", sha, row["when_flat"], row["merged_by"])
        except Exception as e:  # busy, offline: try again next tick
            code = getattr(e, "code", "")
            if code in ("busy", "deployer_offline"):
                return None
            msg = f"Could not queue the deploy: {getattr(e, 'detail', e)}"
            await set_status(pool, cid, st, "deploy_failed", msg)
            await alert(bus, row, f"Change #{cid} not deployed", msg, "important")
            return "deploy_failed"
        flat = " once no position is open" if row["when_flat"] else ""
        await set_status(pool, cid, st, "deploying", f"Deploy #{rid} queued{flat}.",
                         deploy_id=rid)  # fmt: skip
        return "deploying"
    if st == "deploying":
        d = await pool.fetchrow("SELECT status, message FROM deploy_requests WHERE id = $1",
                                row["deploy_id"])  # fmt: skip
        if d is None or d["status"] in ("pending", "waiting_flat", "running"):
            return None
        if d["status"] == "done":
            await set_status(pool, cid, st, "deployed", f"Deployed: {d['message']}")
            if gh is not None and row["issue_number"]:
                try:
                    await gh.comment(row["issue_number"], "Deployed to the server by the owner.")
                    await gh.close_issue(row["issue_number"])
                except GitHubError as e:
                    log.warning("closing issue %s: %s", row["issue_number"], e)
            await alert(bus, row, f"Deployed: {row['title']}", f"Change #{cid} is live on the"
                        " server.", "important")  # fmt: skip
            return "deployed"
        msg = f"Deploy {d['status']}: {d['message']}"
        await set_status(pool, cid, st, "deploy_failed", msg)
        await alert(bus, row, f"Change #{cid}: deploy {d['status']}", msg, "critical")
        return "deploy_failed"
    return None


_scanned: dict[str, datetime] = {}


async def built_elsewhere(pool: Any, bus: Any, gh: GitHub, now: datetime) -> int:
    """Close the drafts and ideas that a commit on main says it built (Jarvis-Change /
    Jarvis-Idea lines): a draft not yet merged becomes 'built' (its issue, if sent, gets a
    comment and is closed); an idea becomes done. How many were closed."""
    closed = 0
    for c in await gh.commits(now - SCAN_BACK):
        msg = str((c.get("commit") or {}).get("message") or "")
        changes, ideas = trailers(msg)
        sha = str(c.get("sha") or "")[:7]
        for cid in sorted(changes):
            row = await pool.fetchrow("SELECT * FROM jarvis_code_changes WHERE id = $1", cid)
            if row is None or row["status"] not in OPEN_DRAFTS:
                continue
            note = f"built in {sha} on main (a Claude session); not sent again"
            if not await set_status(pool, cid, OPEN_DRAFTS, "built", note):
                continue
            await pool.execute(
                "UPDATE jarvis_ideas SET status = 'done', decided_at = now()"
                " WHERE code_change_id = $1 AND status = 'sent'",
                cid,
            )
            if row["issue_number"] and row["status"] != "proposed":
                try:
                    await gh.comment(row["issue_number"], f"Already built in {sha} on main"
                                     f" (Jarvis-Change: #{cid}). Closing.")  # fmt: skip
                    await gh.close_issue(row["issue_number"])
                except (GitHubError, httpx.HTTPError) as e:
                    log.warning("change %s: closing issue: %s", cid, e)
            await alert(bus, row, f"Jarvis change #{cid} was built in {sha}", note)
            closed += 1
        for iid in sorted(ideas):
            n = await pool.execute(
                "UPDATE jarvis_ideas SET status = 'done', decided_at = now()"
                " WHERE id = $1 AND status IN ('open', 'sent')",
                iid,
            )
            closed += n.endswith(" 1")
    return closed


async def tick(pool: Any, bus: Any, gh: GitHub | None, queue: Any,
               now: datetime | None = None) -> int:  # fmt: skip
    """Advance every change in flight; how many moved. Errors are kept on the row."""
    now = now or datetime.now(UTC)
    moved = 0
    last = _scanned.get(gh.repo) if gh else None
    if gh is not None and (last is None or now - last >= SCAN_EVERY):
        _scanned[gh.repo] = now
        try:
            moved += await built_elsewhere(pool, bus, gh, now)
        except (GitHubError, httpx.HTTPError) as e:
            log.warning("scanning main for built changes: %s", e)
    rows = await pool.fetch(
        "SELECT * FROM jarvis_code_changes WHERE status IN"
        " ('sent', 'pr', 'ci_failed', 'merged', 'deploying') ORDER BY id"
    )
    for row in rows:
        try:
            if await step(pool, bus, gh, row, queue, now):
                moved += 1
        except (GitHubError, httpx.HTTPError) as e:
            log.warning("change %s: %s", row["id"], e)
            await pool.execute("UPDATE jarvis_code_changes SET message = $2 WHERE id = $1",
                               row["id"], f"GitHub: {str(e)[:200]} (retrying)")  # fmt: skip
    return moved
