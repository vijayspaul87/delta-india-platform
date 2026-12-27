"""Host-side deployer: parsing, checks, deploy / roll back flow (git, docker and DB faked)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.scripts import deployer as dp

A, B, C = "a" * 40, "b" * 40, "c" * 40


def test_parse_log_and_slug() -> None:
    out = f"{A}\x1ffix: x\x1fClaude\x1f2026-12-12T10:00:00+00:00\nbroken line"
    assert dp.parse_log(out) == [
        {"sha": A, "subject": "fix: x", "author": "Claude", "date": "2026-12-12T10:00:00+00:00"}
    ]
    assert dp.repo_slug("git@github.com:o/r.git") == "o/r"
    assert dp.repo_slug("https://github.com/o/r-x") == "o/r-x"
    assert dp.repo_slug("https://gitlab.com/o/r") is None


def test_ci_summary() -> None:
    ok = {"status": "completed", "conclusion": "success"}
    assert dp.ci_summary([]) == "pending"
    assert dp.ci_summary([ok, {"status": "completed", "conclusion": "skipped"}]) == "success"
    assert dp.ci_summary([ok, {"status": "in_progress", "conclusion": None}]) == "pending"
    assert dp.ci_summary([ok, {"status": "completed", "conclusion": "failure"}]) == "failure"


def test_compose_profiles(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DELTA_ENV=production\n")
    _, prof = dp.compose_cmd(tmp_path)
    assert "monitoring" not in prof and "trading" in prof
    assert "tunnel" not in prof
    (tmp_path / ".env").write_text("GRAFANA_ADMIN_PASSWORD='x'\nTUNNEL_TOKEN=t\n")
    assert {"monitoring", "tunnel"} <= set(dp.compose_cmd(tmp_path)[1])


class Fake(dp.Deployer):
    """Scripted shell: git ancestry from a list, build / health results from flags."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(
            self.shell,
            ["dc"],
            ["--profile", "x"],
            settle_s=0,
            health_timeout_s=0,
            sleep=lambda s: None,
            **kw,
        )
        self.calls: list[list[str]] = []
        # history A -> B (HEAD) -> C (only on origin/main)
        self.head = B
        self.builds_ok = [True]
        self.health_ok = [True]
        self.req: dict[str, Any] | None = None
        self.finished: tuple[str, str] | None = None
        self.alerts: list[str] = []
        self.sqls: list[str] = []
        self.is_flat = True

    def shell(self, args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        self.calls.append(args)
        if args[:3] == ["git", "merge-base", "--is-ancestor"]:
            x, y = args[3], args[4]
            order = [A, B, C]
            y = {"HEAD": self.head, "origin/main": C}.get(y, y)
            x = {"HEAD": self.head}.get(x, x)
            return (0 if order.index(x) <= order.index(y) else 1), ""
        if args[:2] == ["git", "merge"]:
            self.head = args[-1]
            return 0, ""
        if args[:2] == ["git", "reset"]:
            self.head = args[-1]
            return 0, ""
        if "up" in args:
            return (0 if self.builds_ok.pop(0) else 1), "build output"
        return 0, ""

    def _health_once(self) -> str:
        return "" if self.health_ok.pop(0) else "api is unhealthy"

    def refresh_state(self) -> dict[str, Any]:
        return {
            "head": self.head,
            "origin": C,
            "pending": [{"sha": C, "ci": "success"}] if self.head != C else [],
            "recent": [],
        }

    def open_request(self) -> dict[str, Any] | None:
        return self.req

    def sql(self, query: str, **params: Any) -> str:
        self.sqls.append(query)
        return ""

    def finish(self, rid: int, status: str, message: str) -> None:
        self.finished = (status, message)
        self.req = None

    def flat(self) -> bool:
        return self.is_flat

    def alert(self, kind: str, data: dict[str, Any]) -> None:
        self.alerts.append(kind)


def req(kind: str = "deploy", target: str = C, **kw: Any) -> dict[str, Any]:
    return {"id": 1, "kind": kind, "target": target, "when_flat": False, "status": "pending", **kw}


def test_idle() -> None:
    assert Fake().tick() == "idle"


def test_deploy_success() -> None:
    d = Fake()
    d.req = req()
    assert d.tick() == "done"
    assert d.head == C and d.finished == ("done", "running ccccccc")
    assert d.alerts == ["deploy.done"]
    assert ["git", "merge", "--ff-only", C] in d.calls


def test_deploy_unhealthy_rolls_back() -> None:
    d = Fake()
    d.req = req()
    d.builds_ok, d.health_ok = [True, True], [False, True]
    assert d.tick() == "rolled_back"
    assert d.head == B and d.finished and "back on bbbbbbb" in d.finished[1]
    assert ["git", "reset", "--hard", B] in d.calls
    assert d.alerts == ["deploy.failed"]


def test_build_failure_and_failed_rollback() -> None:
    d = Fake()
    d.req = req()
    d.builds_ok = [False, False]
    assert d.tick() == "failed"
    assert d.finished and "ROLL BACK FAILED" in d.finished[1]


def test_refusals() -> None:
    d = Fake()
    d.req = req(target=B)
    assert d.tick() == "refused" and d.finished and "already runs" in d.finished[1]
    d = Fake()
    d.req = req(kind="rollback", target=C)
    assert d.tick() == "refused" and d.finished and "earlier commit" in d.finished[1]
    d = Fake()
    d.req = req(target="HEAD")
    assert d.tick() == "refused"


def test_ci_required() -> None:
    d = Fake(require_ci=True)
    d.refresh_state = lambda: {
        "head": B,
        "origin": C,  # type: ignore[method-assign]
        "pending": [{"sha": C, "ci": "pending"}],
        "recent": [],
    }
    d.req = req()
    assert d.tick() == "refused" and d.finished and "CI is not green" in d.finished[1]


def test_rollback() -> None:
    d = Fake()
    d.req = req(kind="rollback", target=A)
    assert d.tick() == "done" and d.head == A


def test_when_flat_waits() -> None:
    d = Fake()
    d.req = req(when_flat=True)
    d.is_flat = False
    assert d.tick() == "waiting_flat"
    assert any("waiting_flat" in q for q in d.sqls) and d.head == B
    d.is_flat = True
    assert d.tick() == "done"


def test_interrupted_run_is_failed() -> None:
    d = Fake()
    d.req = req(status="running")
    assert d.tick() == "interrupted" and d.finished and d.finished[0] == "failed"


def test_sql_passes_variables() -> None:
    seen: list[tuple[list[str], str | None]] = []

    def sh(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        seen.append((args, input))
        return 0, json.dumps({"ok": 1})

    d = dp.Deployer(sh, ["dc"], [], sleep=lambda s: None)
    assert d.sql("SELECT :'x'", x="it's") == '{"ok": 1}'
    args, stdin = seen[0]
    assert "x=it's" in args and stdin == "SELECT :'x'" and "psql" in args


def test_outside_update_is_recorded_once() -> None:
    d = Fake()
    d.record_outside_update("", B)  # first run: nothing known
    d.record_outside_update(B, B)  # unchanged
    assert d.sqls == []
    d.record_outside_update(A, B)  # moved by `ta update`
    assert len(d.sqls) == 1 and "INSERT INTO deploy_requests" in d.sqls[0]
    assert "server:terminal" in d.sqls[0] and "NOT EXISTS" in d.sqls[0]


def test_a_left_over_sign_in_container_is_not_the_api() -> None:
    """A Claude sign-in runs as `compose run ... api`: it copies the API's health check and
    stays "unhealthy" (nothing serves inside it). It must not fail deploys or roll backs."""
    import json as _json

    rows = [
        {"Service": "api", "Name": "delta-india-api-1", "State": "running", "Health": "healthy",
         "Labels": "com.docker.compose.oneoff=False"},
        {"Service": "api", "Name": "delta-india-api-run-3f9c2a", "State": "running",
         "Health": "unhealthy", "Labels": "com.docker.compose.oneoff=True"},
    ]  # fmt: skip

    def shell(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        if "ps" in args:
            return 0, "\n".join(_json.dumps(r) for r in rows)
        return 0, "asked"  # every agent beating

    d = dp.Deployer(shell, ["dc"], [], sleep=lambda s: None)
    assert d._health_once() == ""
    rows[0]["Health"] = "unhealthy"
    assert d._health_once() == "api is unhealthy"


def test_the_check_after_an_update_names_every_part_that_is_down(capsys: Any) -> None:
    import json as _json

    rows = [{"Service": "api", "Name": "a", "State": "running", "Health": "healthy"},
            {"Service": "alerts", "Name": "b", "State": "restarting", "Health": ""}]  # fmt: skip
    beats = ["alerts\nexecution\nasked"]

    def shell(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        return 0, ("\n".join(_json.dumps(r) for r in rows) if "ps" in args else beats[0])

    d = dp.Deployer(shell, ["dc"], [], sleep=lambda s: None, health_timeout_s=0)
    assert d.problems() == ["alerts is restarting", "execution is not reporting"]
    assert dp.check(d) == 1
    said = capsys.readouterr().out
    assert "NOT HEALTHY" in said and "server.sh logs execution" in said
    beats[0] = "Could not connect"  # no answer is not "all well"
    assert "redis did not answer" in d.problems()
    rows[1]["State"], beats[0] = "running", "asked"
    assert dp.check(d) == 0 and "All parts healthy" in capsys.readouterr().out
    rows.clear()
    assert d.problems() == ["nothing is running"]


def test_the_agent_heartbeat_question_works_in_a_real_shell(tmp_path: Any) -> None:
    """The one-line script, run with a stand-in redis-cli: only the missing agents are named."""
    import os
    import subprocess

    cli = tmp_path / "redis-cli"
    cli.write_text('#!/bin/sh\ncase "$*" in *health:risk) echo 0;; *) echo 1;; esac\n')
    cli.chmod(0o755)

    def shell(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        if "ps" in args:
            return 0, '{"Service": "api", "Name": "a", "State": "running", "Health": ""}'
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "REDIS_PASSWORD": "x"}
        p = subprocess.run(args[-3:], env=env, capture_output=True, text=True, check=False)  # noqa: S603
        return p.returncode, p.stdout

    d = dp.Deployer(shell, ["dc"], [], sleep=lambda s: None)
    assert d.problems() == ["risk is not reporting"]


def test_left_over_sign_ins_are_removed() -> None:
    d = Fake()
    out = "\n".join([
        "a1\tdelta-india-api-run-3f9c\t\"claude setup-token\"\t2 hours ago",
        "a2\tdelta-claude-signin-7\t\"claude setup-token\"\t3 minutes ago",
        "a3\tdelta-india-api-run-77aa\t\"claude setup-token\"\t5 minutes ago",  # by hand, now
        "a4\tdelta-india-api-run-1234\t\"python -m engine.db.migrate\"\t3 hours ago",
    ])  # fmt: skip
    base = d.shell

    def shell(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
        if args[:2] == ["docker", "ps"]:
            d.calls.append(args)
            return 0, out
        return base(args, input=input, timeout=timeout)

    d.sh = shell
    assert d.tick() == "idle"
    assert ["docker", "rm", "-f", "a1", "a2"] in d.calls


def test_the_container_of_a_removed_service_is_removed() -> None:
    services = "api\nsetups\n"

    def run_tick() -> Fake:
        d = Fake()
        base = d.shell

        def shell(args: list[str], *, input: str | None = None, timeout: float = 0) -> Any:
            if args[-2:] == ["config", "--services"]:
                return 0, services
            if args[:3] == ["docker", "ps", "-aq"]:
                assert "label=com.docker.compose.project=delta-india" in args
                return 0, "c1\n"
            return base(args, input=input, timeout=timeout)

        d.sh = shell
        assert d.tick() == "idle"
        return d

    assert ["docker", "rm", "-f", "c1"] in run_tick().calls
    services += "autopilot\n"  # rolled back to a version that has it: left alone
    assert ["docker", "rm", "-f", "c1"] not in run_tick().calls
