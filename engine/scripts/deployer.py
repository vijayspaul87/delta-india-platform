"""Host-side deployer for the Deploy button (docs/SERVER_RUNBOOK.md, "Deploying from the app").

Runs on the VPS as the `tradearena` user from a systemd timer (`tradearena-deployer.timer`,
every 30 s), in the repo checkout, with the system python3: standard library only, because it
runs outside the containers. Pull-based, no inbound ports. Each tick it:

1. `git fetch`es origin/main (read-only deploy key) and writes HEAD, origin/main, the commits
   not deployed yet (with their CI state when a read-only GitHub token is configured) and the
   recent history to `deploy_state`, which the API reads;
2. takes the open request from `deploy_requests` (inserted by `POST /deploy`), waits while
   positions are open if it asked for "deploy when flat", then fast-forwards (or, for a roll
   back, resets) to the target, rebuilds with `docker compose up -d --build`, waits for the API
   and every agent to report healthy, and on failure resets to the previous commit and
   rebuilds again. The log goes to the request row; the result goes to the ALERTS stream.

The API container never gets Docker or git: it only reads and writes those two tables.
Optional settings, in /etc/tradearena/deployer.env (systemd EnvironmentFile):
  GITHUB_TOKEN=...          read-only token (Actions + Commit statuses: read) for CI state
  DEPLOY_REQUIRE_CI=true    refuse commits whose CI is not green (default: true with a token)
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from engine.scripts import claudeconnect

AGENTS = [
    "market_data",
    "risk",
    "execution",
    "reconciliation",
    "strategy_runner",
    "alerts",
    "news",
    "setups",
    "reviewer",
    "jarvis",
]
OPEN = ("pending", "waiting_flat", "running")
FINAL_CI = ("success", "failure")
LOG_MAX = 100_000
STEP_MAX = 6_000
SEP = "\x1f"


class Shell(Protocol):
    def __call__(
        self, args: list[str], *, input: str | None = None, timeout: float = 900
    ) -> tuple[int, str]: ...


def run(args: list[str], *, input: str | None = None, timeout: float = 900) -> tuple[int, str]:
    try:
        p = subprocess.run(  # noqa: S603 - fixed argv, no shell
            args, input=input, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout:.0f} s: {' '.join(args[:6])}"
    return p.returncode, (p.stdout + p.stderr).strip()


def parse_log(out: str) -> list[dict[str, str]]:
    """Lines of `git log --format=%H<US>%s<US>%an<US>%cI`."""
    commits = []
    for line in out.splitlines():
        parts = line.split(SEP)
        if len(parts) == 4:
            commits.append(
                {"sha": parts[0], "subject": parts[1], "author": parts[2], "date": parts[3]}
            )
    return commits


def repo_slug(remote: str) -> str | None:
    m = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", remote.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def ci_summary(check_runs: list[dict[str, Any]]) -> str:
    """success / failure / pending from a commit's GitHub check runs."""
    if not check_runs:
        return "pending"
    if any(
        c.get("conclusion")
        in ("failure", "timed_out", "cancelled", "action_required", "startup_failure")
        for c in check_runs
    ):
        return "failure"
    if all(c.get("status") == "completed" for c in check_runs):
        return "success"
    return "pending"


def github_ci(slug: str, sha: str, token: str) -> str:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{slug}/commits/{sha}/check-runs?per_page=100",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "tradearena-deployer",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310
            return ci_summary(json.load(r).get("check_runs") or [])
    except Exception:
        return "unknown"


def env_file(path: Path) -> dict[str, str]:
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    return out


def compose_cmd(repo: Path) -> tuple[list[str], list[str]]:
    """The compose command and the profiles `scripts/server.sh up` starts."""
    base = ["docker", "compose", "-f", "infra/docker-compose.yml", "--env-file", ".env"]
    env = env_file(repo / ".env")
    profiles = ["trading", "control"]
    if env.get("TUNNEL_TOKEN"):
        profiles.append("tunnel")
    if env.get("GRAFANA_ADMIN_PASSWORD"):
        profiles.append("monitoring")
    if env.get("MATTERMOST_DB_PASSWORD"):
        profiles.append("chat")
    return base, [a for p in profiles for a in ("--profile", p)]


@dataclass
class Deployer:
    sh: Shell
    compose: list[str]
    profiles: list[str]
    token: str = ""
    require_ci: bool = False
    slug: str | None = None
    settle_s: float = 40
    health_timeout_s: float = 240
    sleep: Callable[[float], None] = time.sleep
    log: list[str] = field(default_factory=list)
    env_path: Path = Path(".env")
    term: Callable[[list[str]], claudeconnect.Term] = claudeconnect.PtyTerm

    # ------------------------------------------------------------------ helpers
    def sql(self, query: str, **params: Any) -> str:
        args = [
            *self.compose,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "delta",
            "-d",
            "delta",
            "-qAt",
            "-v",
            "ON_ERROR_STOP=1",
        ]
        for k, v in params.items():
            args += ["-v", f"{k}={'' if v is None else v}"]
        for attempt in range(5):
            rc, out = self.sh(args, input=query, timeout=60)
            if rc == 0:
                return out
            if attempt < 4:
                self.sleep(3)
        raise RuntimeError(f"database: {out[-500:]}")

    def git(self, *args: str) -> tuple[int, str]:
        return self.sh(["git", *args], timeout=300)

    def rev(self, ref: str) -> str:
        rc, out = self.git("rev-parse", "--verify", f"{ref}^{{commit}}")
        if rc != 0:
            raise RuntimeError(f"git rev-parse {ref}: {out}")
        return out.strip()

    def commits(self, rng: str, n: int) -> list[dict[str, str]]:
        rc, out = self.git("log", f"-n{n}", f"--format=%H{SEP}%s{SEP}%an{SEP}%cI", rng)
        return parse_log(out) if rc == 0 else []

    def alert(self, kind: str, data: dict[str, Any]) -> None:
        script = (
            'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning XADD alerts MAXLEN "~" 100000'
            ' "*" kind "$1" data "$2" >/dev/null'
        )
        self.sh(
            [
                *self.compose,
                "exec",
                "-T",
                "redis",
                "sh",
                "-c",
                script,
                "sh",
                kind,
                json.dumps(data),
            ],
            timeout=30,
        )

    def step(self, title: str, args: list[str], timeout: float = 1800) -> bool:
        self.log.append(f"$ {title}")
        rc, out = self.sh(args, timeout=timeout)
        if out:
            self.log.append(out[-STEP_MAX:])
        self.log.append(f"-> exit {rc}")
        return rc == 0

    def save_log(self, rid: int) -> None:
        text = "\n".join(self.log)[-LOG_MAX:]
        self.sql("UPDATE deploy_requests SET log = :'log' WHERE id = :'id'", log=text, id=rid)

    # ------------------------------------------------------------------ state
    def refresh_state(self) -> dict[str, Any]:
        rc, out = self.git("fetch", "--quiet", "origin", "main")
        fetch_error = None if rc == 0 else out[-500:] or f"git fetch exit {rc}"
        head, origin = self.rev("HEAD"), self.rev("origin/main")
        pending = self.commits("HEAD..origin/main", 30)
        recent = self.commits("HEAD", 15)
        was = self.sql("SELECT head FROM deploy_state WHERE id = 1").strip()
        self.record_outside_update(was, head)
        old = self.sql("SELECT pending FROM deploy_state WHERE id = 1")
        known = {c["sha"]: c.get("ci") for c in (json.loads(old) if old else [])}
        for i, c in enumerate(pending):
            ci = known.get(c["sha"])
            if ci not in FINAL_CI:
                ci = (
                    github_ci(self.slug, c["sha"], self.token)
                    if (self.token and self.slug and i < 10)
                    else "unknown"
                )
            c["ci"] = ci or "unknown"
        self.sql(
            "INSERT INTO deploy_state (id, head, origin_main, pending, recent, require_ci,"
            " fetch_error, checked_at) VALUES (1, :'head', :'origin', :'pending'::jsonb,"
            " :'recent'::jsonb, :'req'::boolean, NULLIF(:'err', ''), now())"
            " ON CONFLICT (id) DO UPDATE SET head = EXCLUDED.head,"
            " origin_main = EXCLUDED.origin_main, pending = EXCLUDED.pending,"
            " recent = EXCLUDED.recent, require_ci = EXCLUDED.require_ci,"
            " fetch_error = EXCLUDED.fetch_error, checked_at = now()",
            head=head,
            origin=origin,
            pending=json.dumps(pending),
            recent=json.dumps(recent),
            req=str(self.require_ci).lower(),
            err=fetch_error or "",
        )
        return {"head": head, "origin": origin, "pending": pending, "recent": recent}

    def record_outside_update(self, was: str, head: str) -> None:
        """The server moved to another commit without the Deploy button (`ta update`, a git
        pull): add it to the history as done, so Settings -> Deployments shows every change.
        Skipped while a request is open and when the newest request already put HEAD there."""
        if not was or was == head:
            return
        self.sql(
            "INSERT INTO deploy_requests (kind, target, previous, status, requested_by,"
            " requested_at, started_at, finished_at, message)"
            " SELECT 'deploy', :'head', :'was', 'done', 'server:terminal', now(), now(), now(),"
            " 'updated from the terminal (ta update)'"
            " WHERE NOT EXISTS (SELECT 1 FROM deploy_requests"
            "  WHERE status IN ('pending', 'waiting_flat', 'running'))"
            " AND COALESCE((SELECT target FROM deploy_requests ORDER BY id DESC LIMIT 1), '')"
            "  <> :'head'",
            head=head,
            was=was,
        )

    def open_request(self) -> dict[str, Any] | None:
        out = self.sql(
            "SELECT row_to_json(r) FROM (SELECT id, kind, target, when_flat, status"
            " FROM deploy_requests WHERE status IN ('pending','waiting_flat','running')"
            " ORDER BY id LIMIT 1) r"
        )
        return json.loads(out) if out else None

    def finish(self, rid: int, status: str, message: str) -> None:
        self.sql(
            "UPDATE deploy_requests SET status = :'st', message = :'msg', finished_at = now(),"
            " log = :'log' WHERE id = :'id'",
            st=status,
            msg=message[:1000],
            log="\n".join(self.log)[-LOG_MAX:],
            id=rid,
        )

    # ------------------------------------------------------------------ deploy
    def healthy(self) -> tuple[bool, str]:
        """Wait for every container to run, the API to be healthy and every agent to beat."""
        self.sleep(self.settle_s)  # old heartbeats (30 s TTL) expire first
        deadline = time.monotonic() + self.health_timeout_s
        why = "no check ran"
        while True:
            why = self._health_once()
            if not why:
                return True, "healthy"
            if time.monotonic() >= deadline:
                return False, why
            self.sleep(5)

    def _health_once(self) -> str:
        return "; ".join(self.problems())

    def problems(self) -> list[str]:
        """Every part that is not up, by name ([]: all healthy)."""
        rc, out = self.sh(
            [*self.compose, *self.profiles, "ps", "-a", "--format", "json"], timeout=60
        )
        if rc != 0:
            return [f"docker compose ps failed: {out[-300:]}"]
        rows = [json.loads(x) for x in out.splitlines() if x.strip().startswith(("{", "["))]
        if len(rows) == 1 and isinstance(rows[0], list):  # older compose prints one array
            rows = rows[0]
        if not rows:
            return ["nothing is running"]
        bad: dict[str, str] = {}
        for r in rows:
            if is_one_off(r):  # `compose run` copies (e.g. a Claude sign-in): not the service
                continue
            name, state, health = str(r.get("Service")), r.get("State"), r.get("Health") or ""
            if state != "running":
                bad[name] = f"{name} is {state}"
            elif health and health != "healthy":
                bad[name] = f"{name} is {health}"
        # the agents whose heartbeat is missing, then "asked" (so silence is not good news)
        ask = (
            f"for a in {' '.join(AGENTS)}; do"
            ' [ "$(redis-cli -a "$REDIS_PASSWORD" --no-auth-warning exists "health:$a")" = 1 ]'
            ' || echo "$a"; done; echo asked'
        )
        rc, out = self.sh([*self.compose, "exec", "-T", "redis", "sh", "-c", ask], timeout=30)
        said = out.split()
        if rc != 0 or not said or said[-1] != "asked":
            bad.setdefault("redis", "redis did not answer")
        else:
            for a in said:
                if a in AGENTS:
                    bad.setdefault(a, f"{a} is not reporting")
        return list(bad.values())

    def switch(self, kind: str, target: str) -> bool:
        if kind == "deploy":
            return self.step(
                f"git merge --ff-only {target[:12]}", ["git", "merge", "--ff-only", target]
            )
        return self.step(f"git reset --hard {target[:12]}", ["git", "reset", "--hard", target])

    def build(self) -> bool:
        return self.step(
            "docker compose up -d --build", [*self.compose, *self.profiles, "up", "-d", "--build"]
        )

    def check(self, req: dict[str, Any], state: dict[str, Any]) -> str | None:
        """Why this request may not run, or None."""
        target, kind = req["target"], req["kind"]
        if not re.fullmatch(r"[0-9a-f]{40}", target):
            return "target is not a full commit id"
        if target == state["head"]:
            return "the server already runs this commit"
        if kind == "deploy":
            if self.git("merge-base", "--is-ancestor", target, "origin/main")[0] != 0:
                return "only commits on origin/main can be deployed"
            if self.git("merge-base", "--is-ancestor", "HEAD", target)[0] != 0:
                return "not a fast-forward from the running commit"
            ci = next((c.get("ci") for c in state["pending"] if c["sha"] == target), "unknown")
            if self.require_ci and ci != "success":
                return f"CI is not green for this commit ({ci})"
        elif self.git("merge-base", "--is-ancestor", target, "HEAD")[0] != 0:
            return "roll back only to an earlier commit of the running history"
        return None

    def flat(self) -> bool:
        return self.sql("SELECT count(*) FROM positions WHERE size <> 0").strip() == "0"

    # ------------------------------------------------------------------ Claude plan
    def next_pending(self) -> int | None:
        out = self.sql(
            "UPDATE claude_connect SET status = 'failed', message = 'stopped (deployer restart)',"
            " finished_at = now() WHERE status IN ('starting', 'link', 'code', 'saving');"
            " SELECT id FROM claude_connect WHERE status = 'pending' ORDER BY id LIMIT 1"
        ).strip()
        return int(out.splitlines()[-1]) if out else None

    def update(self, rid: int, status: str, url: str = "", message: str = "") -> None:
        self.sql(
            "UPDATE claude_connect SET status = :'st', url = NULLIF(:'url', ''),"
            " message = :'msg', code = NULL, updated_at = now(), finished_at = CASE WHEN"
            " :'st' IN ('done', 'failed', 'cancelled') THEN now() END WHERE id = :'id'",
            st=status,
            url=url,
            msg=message[:500],
            id=rid,
        )

    def poll(self, rid: int) -> tuple[str, str]:
        out = self.sql(
            "SELECT status || chr(31) || coalesce(code, '') FROM claude_connect WHERE id = :'id'",
            id=rid,
        ).strip()
        status, _, code = out.partition(SEP)
        return status, code

    def claude_connect(self) -> str | None:
        """Settings -> Claude plan: one waiting sign-in (engine/scripts/claudeconnect.py)."""
        rid = self.next_pending()
        if rid is None:
            return None
        name = f"{SIGNIN_PREFIX}{rid}"
        args = [*self.compose, "--profile", "control", "run", "--rm", "--no-deps",
                "--name", name,
                "-e", "HOME=/tmp", "-e", "TERM=xterm", "-e", "DISABLE_TELEMETRY=1",
                "--entrypoint", "claude", "api", "setup-token"]  # fmt: skip

        def restart() -> bool:
            return self.step(
                "restart the AI services with the Claude plan",
                [*self.compose, *self.profiles, "up", "-d", "--no-build", *claudeconnect.SERVICES],
                timeout=600,
            )

        try:
            status = claudeconnect.connect(
                self, rid, lambda: self.term(args), self.env_path, restart, sleep=self.sleep
            )
        except Exception as e:  # never leave the row hanging
            self.update(rid, "failed", message=claudeconnect.redact(f"sign-in failed: {e}"))
            status = "failed"
        finally:  # closing our end does not stop the container: remove it
            self.sh(["docker", "rm", "-f", name], timeout=60)
        if status == "done":
            self.alert("claude.connected", {"severity": "info",
                       "title": "Claude plan connected: the AI runs on it now"})  # fmt: skip
        return f"claude {status}"

    def remove_stale_signins(self) -> None:
        """Sign-in containers left running by an earlier run (before they were removed after
        each try, they stayed waiting for input). Only this deployer starts sign-ins, one at
        a time, inside a tick: at the start of a tick any of ours is left over. Ones started by
        hand (server.sh claude-token) are left alone for 30 minutes."""
        rc, out = self.sh(
            ["docker", "ps", "-a", "--filter", "label=com.docker.compose.oneoff=True",
             "--format", "{{.ID}}\t{{.Names}}\t{{.Command}}\t{{.RunningFor}}"],
            timeout=60,
        )  # fmt: skip
        if rc != 0:
            return
        old = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) < 4 or "claude" not in parts[2]:
                continue
            ours = parts[1].startswith(SIGNIN_PREFIX)
            m = re.search(r"(\d+) minutes", parts[3])
            stale = re.search(r"hour|day|week|month", parts[3]) or (m and int(m.group(1)) >= 30)
            if ours or stale:
                old.append(parts[0])
        if old:
            self.step(f"remove {len(old)} leftover Claude sign-in container(s)",
                      ["docker", "rm", "-f", *old], timeout=120)  # fmt: skip

    def remove_retired(self) -> None:
        """Containers of services this app no longer has: `up` leaves them running the old
        code. Only named ones, and only while the running compose file has no such service."""
        for name in RETIRED:
            rc, services = self.sh([*self.compose, *self.profiles, "config", "--services"],
                                   timeout=60)  # fmt: skip
            if rc != 0 or not services.strip() or name in services.split():
                continue
            rc, out = self.sh(
                ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}",
                 "--filter", f"label=com.docker.compose.service={name}"],
                timeout=60,
            )  # fmt: skip
            if rc == 0 and out.split():
                self.step(f"remove the old {name} container",
                          ["docker", "rm", "-f", *out.split()], timeout=120)  # fmt: skip

    def tick(self) -> str:
        with contextlib.suppress(Exception):
            self.remove_stale_signins()
        with contextlib.suppress(Exception):
            self.remove_retired()
        try:  # never in the way of a deploy (e.g. before the table's migration has run)
            connected = self.claude_connect()
        except RuntimeError as e:
            print(f"deployer: claude plan: {e}", file=sys.stderr)
            connected = None
        state = self.refresh_state()
        req = self.open_request()
        if req is None:
            return connected or "idle"
        rid, kind, target = int(req["id"]), req["kind"], req["target"]
        short = target[:7]
        if req["status"] == "running":
            self.log = ["The deployer stopped during this deploy (restart or crash)."]
            self.finish(rid, "failed", "interrupted: check `bash scripts/server.sh status`")
            self.alert(
                "deploy.failed",
                {"severity": "critical", "title": "Deploy interrupted", "commit": short},
            )
            return "interrupted"
        why = self.check(req, state)
        if why:
            self.log = [f"Refused: {why}"]
            self.finish(rid, "failed", why)
            self.alert(
                "deploy.failed",
                {
                    "severity": "important",
                    "title": "Deploy refused",
                    "commit": short,
                    "reason": why,
                },
            )
            return "refused"
        if req["when_flat"] and not self.flat():
            if req["status"] != "waiting_flat":
                self.sql(
                    "UPDATE deploy_requests SET status = 'waiting_flat' WHERE id = :'id'", id=rid
                )
            return "waiting_flat"

        previous = state["head"]
        self.sql(
            "UPDATE deploy_requests SET status = 'running', previous = :'prev',"
            " started_at = now() WHERE id = :'id'",
            prev=previous,
            id=rid,
        )
        self.log = [f"{kind} {previous[:7]} -> {short}"]
        ok = self.switch(kind, target)
        self.save_log(rid)
        ok = ok and self.build()
        self.save_log(rid)
        reason = "git or build failed"
        if ok:
            ok, reason = self.healthy()
            self.log.append(f"health: {reason}")
        if ok:
            self.finish(rid, "done", f"running {short}")
            self.alert(
                "deploy.done",
                {
                    "severity": "important",
                    "title": f"Deployed {short}",
                    "kind": kind,
                    "commit": short,
                },
            )
            self.refresh_state()
            return "done"

        self.log.append(f"FAILED ({reason}); rolling back to {previous[:7]}")
        self.save_log(rid)
        back = self.step(f"git reset --hard {previous[:12]}", ["git", "reset", "--hard", previous])
        back = back and self.build()
        if back:
            back, why2 = self.healthy()
            self.log.append(f"health after roll back: {why2}")
        status = "rolled_back" if back else "failed"
        msg = f"{reason}; " + (f"back on {previous[:7]}" if back else "ROLL BACK FAILED")
        self.finish(rid, status, msg)
        self.alert(
            "deploy.failed",
            {"severity": "critical", "title": f"Deploy of {short} failed", "reason": msg},
        )
        self.refresh_state()
        return status


SIGNIN_PREFIX = "delta-claude-signin-"
PROJECT = "delta-india"  # name: in infra/docker-compose.yml
RETIRED = ("autopilot",)  # services removed from the compose file


def is_one_off(row: dict[str, Any]) -> bool:
    """A `docker compose run` container: it copies a service's health check but is not it."""
    labels = row.get("Labels") or ""
    return (
        "com.docker.compose.oneoff=True" in labels
        or "-run-" in (row.get("Name") or "")
        or (row.get("Name") or "").startswith(SIGNIN_PREFIX)
    )


def check(d: Deployer) -> int:
    """After `server.sh update`: wait until every part is up, or say which are not. Only looks."""
    print("Checking that every part came back (up to 5 minutes)...", flush=True)
    ok, why = d.healthy()
    if ok:
        print("All parts healthy.")
        return 0
    print("NOT HEALTHY after the update:")
    for p in why.split("; "):
        print(f"  - {p}")
        if " is " in p:
            print(f"    see why: bash scripts/server.sh logs {p.split(' is ')[0]}")
    print("Nothing was rolled back. Settings -> Deployments can roll back to the version before.")
    return 1


def main(argv: list[str]) -> int:
    if argv[1:] not in (["tick"], ["check"]):
        print("usage: python3 -m engine.scripts.deployer tick|check", file=sys.stderr)
        return 2
    repo = Path.cwd()
    if not (repo / ".git").exists() or not (repo / "infra/docker-compose.yml").exists():
        print("run from the repo checkout", file=sys.stderr)
        return 2
    token = os.environ.get("GITHUB_TOKEN", "")
    req_ci = os.environ.get("DEPLOY_REQUIRE_CI", "true" if token else "false").lower() == "true"
    compose, profiles = compose_cmd(repo)
    _, remote = run(["git", "remote", "get-url", "origin"])
    d = Deployer(
        run, compose, profiles, token=token, require_ci=req_ci, slug=repo_slug(remote),
        env_path=repo / ".env",
    )  # fmt: skip
    if argv[1:] == ["check"]:
        return check(d)
    try:
        print(d.tick())
    except RuntimeError as e:  # e.g. the database is not up or not migrated yet
        print(f"deployer: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
