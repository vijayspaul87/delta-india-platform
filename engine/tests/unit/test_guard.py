"""scripts/guard.py: Claude can't commit or push a secret or withdrawal code."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).parents[3] / "scripts" / "guard.py"
KEY = "sk-" + "ant-" + "api03-" + "x" * 30


@pytest.fixture
def repo(tmp_path):
    def git(*a):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", tmp_path, *who, *a], check=True, capture_output=True)  # noqa: S603, S607

    (tmp_path / "scripts").mkdir()
    shutil.copy(GUARD, tmp_path / "scripts")
    (tmp_path / ".gitignore").write_text(".env\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "start")

    def run(cmd="git add -A && git commit -m x"):
        r = subprocess.run(  # noqa: S603
            [sys.executable, tmp_path / "scripts/guard.py"],
            input=json.dumps({"tool_input": {"command": cmd}}),
            capture_output=True,
            text=True,
        )
        return r.returncode, r.stderr

    return tmp_path, git, run


def test_clean_changes_and_other_commands_pass(repo):
    d, _, run = repo
    (d / ".env").write_text(f"K={KEY}")  # ignored by git, so it can't be committed
    (d / "a.py").write_text('"""Withdrawals are never allowed. Rupee deposit / withdraw rate."""\n')
    assert run() == (0, "")
    (d / "a.py").write_text(KEY)
    assert run("ls && git status") == (0, "")


@pytest.mark.parametrize(
    "file,text,what",
    [
        ("notes.md", f"use {KEY}", "notes.md:1: a Claude key"),
        ("c.py", "\nDELTA_TRADE_API_SECRET=" + "a1" * 10, "c.py:2: a Delta key"),
        ("server.pem", "x", "server.pem: a file that holds secrets"),
        (".env.prod", "x", ".env.prod: a file that holds secrets"),
        ("pay.py", 'post("/v2/wallet/withdrawals")', "pay.py:1: withdrawal code"),
        ("web/pay.ts", "await withdrawAll(5)", "web/pay.ts:1: withdrawal code"),
    ],
)
def test_refused_new_or_staged_and_the_secret_is_never_shown(repo, file, text, what):
    d, git, run = repo
    (d / file).parent.mkdir(exist_ok=True)
    (d / file).write_text(text)
    for _ in range(2):
        code, err = run()
        assert code == 2 and what in err and "x" * 30 not in err and "a1a1" not in err
        git("add", "-A")


def test_a_secret_committed_then_deleted_still_stops_the_push(repo):
    d, git, run = repo
    (d / "a.py").write_text(KEY)
    git("add", "-A")
    git("commit", "-qm", "oops")
    git("rm", "-q", "a.py")
    git("commit", "-qm", "gone")
    assert run("git push origin HEAD:main")[0] == 2


def test_force_add_and_an_unreadable_repo_are_refused(repo):
    d, _, run = repo
    assert run("git add -f .env && git commit -m x")[0] == 2
    shutil.rmtree(d / ".git")
    assert run()[0] == 2


def test_the_hook_is_on():
    s = json.loads((GUARD.parents[1] / ".claude/settings.json").read_text())
    assert "scripts/guard.py" in s["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
