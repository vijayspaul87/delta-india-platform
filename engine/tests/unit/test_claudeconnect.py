"""Connecting the Claude plan from the app (engine/scripts/claudeconnect.py and the deployer's
part): Claude Code's sign-in faked as a terminal; the link goes to the row, the code is typed
in, the token lands in .env only (600), the AI services restart; cancel, no code, no link and a
refused code all end cleanly, and a token never reaches a message."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from engine.scripts import claudeconnect as cc
from engine.scripts import deployer as dp

LINK = "https://claude.ai/oauth/authorize?IDRxqUCoWElQFt6oSwJw4Xv01E2faMdKziHP2x5rKkU8"
TOKEN = "sk-ant-oat01-" + "Ab3_x-Q9zK" * 9 + "w7AA"  # 108 long, like the real ones


class FakeTerm:
    def __init__(self, after_code: str = f"\x1b[2mYour token:\x1b[22m\r\n{TOKEN}\r\n") -> None:
        self.out = [
            "\x1b[1mWelcome to Claude Code\x1b[0m\r\n",
            f"\x1b]8;id=1;{LINK}\x07\x1b[2m{LINK}\x1b[22m\x1b]8;;\x07\r\n",
            "Paste code here if prompted > ",
        ]
        self.after_code, self.typed, self.closed = after_code, [], False

    def read(self, timeout: float) -> str:
        return self.out.pop(0) if self.out else ""

    def write(self, text: str) -> None:
        self.typed.append(text)
        self.out.append(self.after_code)

    def close(self) -> None:
        self.closed = True


class FakeStore:
    def __init__(self, polls: list[tuple[str, str]]) -> None:
        self.updates: list[tuple[str, str, str]] = []
        self.polls = polls

    def next_pending(self) -> int | None:
        return 7

    def update(self, rid: int, status: str, url: str = "", message: str = "") -> None:
        self.updates.append((status, url, message))

    def poll(self, rid: int) -> tuple[str, str]:
        return self.polls.pop(0) if self.polls else ("link", "")


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        self.t += 1
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def run(store: FakeStore, term: FakeTerm, env: Path, restart_ok: bool = True) -> str:
    c = Clock()
    restarted: list[bool] = []

    def restart() -> bool:
        restarted.append(True)
        return restart_ok

    out = cc.connect(store, 7, lambda: term, env, restart, now=c.now, sleep=c.sleep,
                     code_wait_s=60)  # fmt: skip
    assert term.closed
    store.restarted = restarted  # type: ignore[attr-defined]
    return out


def test_sign_in_writes_the_token_to_env_only(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1\nCLAUDE_CODE_OAUTH_TOKEN=old\nB=2\n")
    env.chmod(0o600)
    store, term = FakeStore([("link", ""), ("code", "abc123#def456")]), FakeTerm()
    assert run(store, term, env) == "done"
    assert term.typed == ["abc123#def456\r"]
    assert [u[0] for u in store.updates] == ["starting", "link", "saving", "done"]
    assert store.updates[1][1] == LINK
    assert env.read_text() == f"A=1\nCLAUDE_CODE_OAUTH_TOKEN={TOKEN}\nB=2\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert store.restarted == [True]  # type: ignore[attr-defined]
    assert all(TOKEN not in m for _, _, m in store.updates)


def test_cancel_no_code_no_link_and_a_refused_code(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1\n")
    assert run(FakeStore([("cancelled", "")]), FakeTerm(), env) == "cancelled"
    s = FakeStore([])
    assert run(s, FakeTerm(), env) == "failed" and "No code within" in s.updates[-1][2]
    t = FakeTerm()
    t.out = ["Error: could not start the sign-in\r\n"]
    s = FakeStore([])
    assert run(s, t, env) == "failed"
    assert (
        s.updates[-1][2] == "Claude Code gave no sign-in link: Error: could not start the sign-in"
    )
    s = FakeStore([("code", "bad-code-123")])
    assert run(s, FakeTerm("OAuth error: Invalid code\r\n"), env) == "failed"
    assert "Invalid code" in s.updates[-1][2]
    assert env.read_text() == "A=1\n"  # nothing written on any of these
    # saved but the restart failed: says how to finish
    s = FakeStore([("code", "abc123#def456")])
    assert run(s, FakeTerm(), env, restart_ok=False) == "failed"
    assert "server.sh up" in s.updates[-1][2] and TOKEN in env.read_text()


def test_set_env_appends_and_redact_hides_tokens(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    cc.set_env(env, "K", "v")
    assert env.read_text() == "K=v\n" and stat.S_IMODE(env.stat().st_mode) == 0o600
    cc.set_env(env, "K", "w")
    assert env.read_text() == "K=w\n"
    assert TOKEN not in cc.redact(f"oops {TOKEN} here")


class Dep(dp.Deployer):
    """The deployer's part: its rows faked, the terminal faked, the restart recorded."""

    def __init__(self, env: Path, polls: list[tuple[str, str]]) -> None:
        self.fterm = FakeTerm()
        super().__init__(self.shell, ["dc"], ["--profile", "x"], sleep=lambda s: None,
                         env_path=env, term=self.spawn)  # fmt: skip
        self.store = FakeStore(polls)
        self.calls: list[list[str]] = []
        self.spawned: list[str] = []

    def spawn(self, args: list[str]) -> Any:
        self.spawned = args
        return self.fterm

    def shell(self, args: list[str], *, input: str | None = None, timeout: float = 900) -> Any:
        self.calls.append(args)
        return 0, ""

    def next_pending(self) -> int | None:
        return 7

    def update(self, rid: int, status: str, url: str = "", message: str = "") -> None:
        self.store.update(rid, status, url, message)

    def poll(self, rid: int) -> tuple[str, str]:
        return self.store.poll(rid)


def test_the_deployer_runs_the_sign_in_in_the_engine_image(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("")
    d = Dep(env, [("code", "abc123#def456")])
    assert d.claude_connect() == "claude done"
    assert d.spawned[:5] == ["dc", "--profile", "control", "run", "--rm"]
    assert d.spawned[-4:] == ["--entrypoint", "claude", "api", "setup-token"]
    up = [c for c in d.calls if "up" in c]
    assert up and up[0][-3:] == ["api", "reviewer", "jarvis"] and "--no-build" in up[0]
    assert any("claude.connected" in " ".join(c) for c in d.calls)  # the alert
    assert "--name" in d.spawned and "delta-claude-signin-7" in d.spawned
    # closing our end does not stop the container (it waited forever and failed deploys)
    assert ["docker", "rm", "-f", "delta-claude-signin-7"] in d.calls
    assert TOKEN in env.read_text()
    assert all(TOKEN not in " ".join(c) for c in d.calls)  # never in an argv or a log
    assert all(TOKEN not in line for line in d.log)


def test_the_real_pseudo_terminal(tmp_path: Path) -> None:
    """PtyTerm with a stand-in for `claude setup-token` that needs a real terminal."""
    import sys

    script = (
        "import sys, os\n"
        "assert os.isatty(0), 'no tty'\n"
        f"print('Sign in: \\x1b]8;;{LINK}\\x07{LINK}\\x1b]8;;\\x07', flush=True)\n"
        "code = input('Paste code here if prompted > ')\n"
        f"print('token for ' + code + ': {TOKEN}', flush=True)\n"
        "input()\n"
    )
    env = tmp_path / ".env"
    s = FakeStore([("code", "abc123#def456")])
    out = cc.connect(s, 7, lambda: cc.PtyTerm([sys.executable, "-c", script]), env,
                     lambda: True, sleep=lambda x: None)  # fmt: skip
    assert out == "done" and s.updates[1][1] == LINK
    assert env.read_text() == f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}\n"


def test_a_token_wrapped_by_a_narrow_terminal_is_joined_and_a_cut_one_never_saved(
    tmp_path: Path,
) -> None:
    # the container's terminal was 80 wide: the token ran onto the next line, inside a box
    wrapped = (
        "\x1b[32m✓\x1b[39m Long-lived authentication token created successfully!\r\n\r\n"
        f"│ Your OAuth token (valid for 1 year):\r\n│\r\n│ {TOKEN[:70]}\r\n│ {TOKEN[70:]}\r\n│\r\n"
        "│ Store this token securely. You won't be able to see it again.\r\n"
    )
    assert cc.find_token(wrapped) == TOKEN
    env = tmp_path / ".env"
    s = FakeStore([("code", "abc123#def456")])
    assert run(s, FakeTerm(wrapped), env) == "done"
    assert env.read_text() == f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}\n"
    # only half of it showed: nothing saved, and the message says what came back, hidden
    half = f"Your OAuth token (valid for 1 year):\r\n{TOKEN[:70]}\r\n"
    assert cc.find_token(half) is None
    env.write_text("")
    s = FakeStore([("code", "abc123#def456")])
    assert run(s, FakeTerm(half), env) == "failed" and env.read_text() == ""
    msg = s.updates[-1][2]
    assert "Claude Code said:" in msg and "valid for 1 year" in msg
    assert TOKEN[:30] not in msg and TOKEN[13:60] not in msg
