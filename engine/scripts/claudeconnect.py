"""Connect the owner's Claude plan from the app (Settings -> Claude plan), no SSH needed.

Runs inside the host-side deployer (engine/scripts/deployer.py, every 30 s as `tradearena`),
standard library only. For a request the API inserted into `claude_connect` (after a fresh
passkey/TOTP check) it:

1. starts Claude Code's own sign-in, `claude setup-token`, in the engine image, in a
   pseudo-terminal (it is interactive), and reads the sign-in link it prints;
2. puts the link in the row; the app shows it; the owner signs in in any browser (a phone)
   and pastes the code it gives back into the app, which puts it in the row;
3. types the code in, reads the long-lived token Claude Code prints, writes it to the
   server's `.env` as CLAUDE_CODE_OAUTH_TOKEN (the file stays 600) and restarts the AI
   services (api, reviewer, jarvis) so they use it.

The token never goes to the database, a log, the app or an argv: only into `.env`. The one-time
code is cleared from the row as soon as it is used. A cancel or 10 minutes without a code
stops the sign-in.
"""

from __future__ import annotations

import os
import re
import select
import signal
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

LINK = re.compile(r"https://claude\.ai/oauth/authorize\?[^\s\x07\x1b]+")
ESC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][0-9A-Za-z]")
FAILED = re.compile(r"(?i)(invalid|expired|error|failed)[^\r\n]{0,120}")
KEY = "CLAUDE_CODE_OAUTH_TOKEN"
CODE_WAIT_S = 600
SERVICES = ["api", "reviewer", "jarvis"]


def clean(text: str) -> str:
    return ESC.sub("", text)


def redact(text: str) -> str:
    text = re.sub(r"sk-ant-oat\S*", "sk-ant-oat…(hidden)", text)
    return re.sub(r"[A-Za-z0-9_\-]{40,}", "…(hidden)", text)  # a wrapped token's other half


TOKEN_CHARS = re.compile(r"[A-Za-z0-9_\-]+")
FULL_TOKEN = re.compile(r"sk-ant-oat\d+-[A-Za-z0-9_\-]{90,}")  # Claude's own: 95+ after


def find_token(raw: str) -> str | None:
    """The whole token from Claude Code's screen, also when it wrapped onto the next lines
    (the container's terminal can be 80 wide; the token is ~108). Never a cut-off one."""
    lines = clean(raw).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found = None
    for i, line in enumerate(lines):
        at = line.find("sk-ant-oat")
        if at < 0:
            continue
        m = TOKEN_CHARS.match(line, at + len("sk-ant-oat"))
        tok = "sk-ant-oat" + (m.group(0) if m else "")
        for nxt in lines[i + 1 :]:
            part = nxt.strip().strip("│|").strip()
            if not part or not TOKEN_CHARS.fullmatch(part):
                break
            tok += part
        if FULL_TOKEN.fullmatch(tok):
            found = tok  # the last full one (the screen redraws)
    return found


def tail(raw: str, n: int = 240) -> str:
    """What Claude Code last said, token hidden, for a failure message."""
    return redact(" ".join(clean(raw).split()))[-n:]


class Term(Protocol):
    def read(self, timeout: float) -> str: ...
    def write(self, text: str) -> None: ...
    def close(self) -> None: ...


class PtyTerm:
    """A command in a pseudo-terminal, 500 columns wide (no wrapped link or token)."""

    def __init__(self, args: list[str]) -> None:
        import fcntl
        import pty
        import struct
        import termios

        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # the child
            try:
                os.execvp(args[0], args)  # noqa: S606 - fixed argv
            finally:
                os._exit(127)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 500, 0, 0))

    def read(self, timeout: float) -> str:
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return ""
        try:
            return os.read(self.fd, 65536).decode(errors="replace")
        except OSError:  # the command ended
            raise EOFError from None

    def write(self, text: str) -> None:
        os.write(self.fd, text.encode())

    def close(self) -> None:
        try:
            os.kill(self.pid, signal.SIGTERM)
            time.sleep(1)
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(self.pid, 0)
        except ChildProcessError:
            pass
        os.close(self.fd)


class Store(Protocol):
    """The claude_connect rows (the deployer reads and writes them through psql)."""

    def next_pending(self) -> int | None: ...
    def update(self, rid: int, status: str, url: str = "", message: str = "") -> None: ...
    def poll(self, rid: int) -> tuple[str, str]: ...  # (status, code)


def set_env(path: Path, key: str, value: str) -> None:
    """Set KEY=value in .env (replace or append), atomically, readable by its owner only."""
    lines = path.read_text().splitlines() if path.exists() else []
    out, seen = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key:
            if not seen:
                out.append(f"{key}={value}")
            seen = True
        else:
            out.append(line)
    if not seen:
        out.append(f"{key}={value}")
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def wait_for(
    term: Term, pattern: re.Pattern[str], timeout: float, now: Callable[[], float]
) -> tuple[str | None, str]:
    """Read until `pattern` shows in the cleaned output. Returns (match or None, output)."""
    raw, end = "", now() + timeout
    while now() < end:
        try:
            raw += term.read(1.0)
        except EOFError:
            break
        text = clean(raw)
        m = pattern.search(text) or pattern.search(raw)
        if m:
            return m.group(0), text
    return None, clean(raw)


def connect(
    store: Store,
    rid: int,
    spawn: Callable[[], Term],
    env_path: Path,
    restart: Callable[[], bool],
    *,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    code_wait_s: float = CODE_WAIT_S,
) -> str:
    """One sign-in, start to end. Returns the final status."""
    store.update(rid, "starting", message="Starting the sign-in on the server")
    term = spawn()
    try:
        link, out = wait_for(term, LINK, 120, now)
        if link is None:
            why = FAILED.search(out)
            msg = "Claude Code gave no sign-in link" + (f": {why.group(0)}" if why else "")
            store.update(rid, "failed", message=redact(msg))
            return "failed"
        store.update(rid, "link", url=link, message="Open the link, sign in, paste the code")
        end = now() + code_wait_s
        code = ""
        while now() < end:
            status, code = store.poll(rid)
            if status == "cancelled":
                return "cancelled"
            if status == "code" and code:
                break
            sleep(2)
        else:
            store.update(rid, "failed", message="No code within 10 minutes: start again")
            return "failed"
        store.update(rid, "saving", message="Checking the code")  # also clears the code
        term.write(code.strip() + "\r")
        token, raw = None, ""
        end = now() + 120
        while now() < end and token is None:
            try:
                raw += term.read(1.0)
            except EOFError:
                break
            token = find_token(raw)
        if token is None:
            why = FAILED.search(clean(raw))
            said = why.group(0) if why else tail(raw)
            msg = "No token came back: try again" + (f". Claude Code said: {said}" if said else "")
            store.update(rid, "failed", message=redact(msg))
            return "failed"
        set_env(env_path, KEY, token)
    finally:
        term.close()
    if not restart():
        store.update(rid, "failed", message="Saved, but the AI services did not restart: "
                     "run `bash scripts/server.sh up`")  # fmt: skip
        return "failed"
    store.update(rid, "done", message="Connected: the AI now runs on your Claude plan")
    return "done"
