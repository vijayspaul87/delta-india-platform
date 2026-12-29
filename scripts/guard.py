#!/usr/bin/env python3
"""Stops Claude before a commit or push that holds a secret or withdrawal code (PLAN.md §8).

A Claude Code hook (.claude/settings.json, PreToolUse on Bash). It reads the uncommitted changes and
the commits no remote has yet; GitHub's gitleaks looks only after the push, when a key is already
out. Exit 2 = refused, with the file and line but never the secret itself. By hand:
python3 scripts/guard.py
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GIT = re.compile(r"\bgit\b[^|;&\n]*\s(commit|push)\b")
FORCE_ADD = re.compile(r"\bgit\b[^|;&\n]*\sadd\b[^|;&\n]*\s(-\w*f\w*|--force)\b")
SECRET_FILE = re.compile(
    r"(^|/)(\.env(\..+)?|[^/]+\.(pem|key|p12|pfx|jks|keystore))$|(^|/)secrets/"
)
SECRETS = {
    "a private key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "a Delta key": r"(?i)DELTA_(READ|TRADE)_API_(KEY|SECRET)\s*[=:]\s*['\"]?[A-Za-z0-9]{12,}",
    "a Claude key": r"sk-ant-[\w-]{20,}",
    "a GitHub token": r"\b(gh[pousr]_\w{30,}|github_pat_\w{30,})",
    "an AWS key": r"\bAKIA[A-Z0-9]{16}\b",
}
# An address with the word in it, or a call to such a function; plain text about it is fine.
WITHDRAW = re.compile(r"(?i)/[\w/-]*withdraw|withdraw\w*\(")
CODE = re.compile(r"\.(py|tsx?|jsx?|java|sh|sql|ya?ml|json)$")
TESTS = re.compile(r"(^|/)(tests?|e2e)/|\.test\.tsx?$")  # they check that it is refused
FAKES = re.compile(r"^engine/tests/")  # made-up keys, as in .gitleaks.toml


def git(*args: str) -> str:
    cmd = ["git", "-C", str(ROOT), *args]
    r = subprocess.run(cmd, capture_output=True, check=True)  # noqa: S603
    return r.stdout.decode(errors="replace")


def added(patch: str):
    """(file, line number, text) of every line a patch adds; line 0 for the file itself."""
    file, n, head = "", 0, True
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            head = True
        elif head and line.startswith("+++ "):
            file = line[4:].rstrip("\t").removeprefix("b/")
            if file != "/dev/null":
                yield file, 0, ""
        elif line.startswith("@@"):
            head, n = False, int(re.search(r"\+(\d+)", line)[1]) - 1  # type: ignore[index]
        elif not head and line.startswith("+"):
            n += 1
            yield file, n, line[1:]


def changes():
    opts = ("-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
    yield from added(git("-c", "core.quotepath=off", "diff", *opts, "HEAD"))
    yield from added(
        git(
            "-c",
            "core.quotepath=off",
            "log",
            "-p",
            "--format=",
            *opts,
            "HEAD",
            "--not",
            "--remotes",
        )
    )
    for f in git("ls-files", "-z", "--others", "--exclude-standard").split("\0"):
        if f:
            yield f, 0, ""
            p = ROOT / f
            if p.is_file() and not p.is_symlink():
                for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    yield f, i, line


def problems(lines) -> list[str]:
    out = []
    for file, n, text in lines:
        if n == 0:
            if SECRET_FILE.search(file) and not file.endswith(".env.example"):
                out.append(f"{file}: a file that holds secrets")
            continue
        if not FAKES.search(file):
            out += [f"{file}:{n}: {what}" for what, rx in SECRETS.items() if re.search(rx, text)]
        if CODE.search(file) and not TESTS.search(file) and WITHDRAW.search(text):
            out.append(f"{file}:{n}: withdrawal code")
    return list(dict.fromkeys(out))


def main() -> int:
    if not sys.stdin.isatty():
        raw = sys.stdin.read()
        cmd = (
            json.loads(raw).get("tool_input", {}).get("command", "")
            if raw.strip()
            else "git commit"
        )
        if not GIT.search(cmd):
            return 0
        if FORCE_ADD.search(cmd):
            print(
                "Refused: `git add --force` with a commit or push. Add first, alone.",
                file=sys.stderr,
            )
            return 2
    try:
        bad = problems(changes())
    except Exception as e:  # can't look = can't say it is safe
        print(f"Refused: the safety check could not read the changes ({e}).", file=sys.stderr)
        return 2
    if bad:
        print(
            "Refused by scripts/guard.py (PLAN.md §8). Take these out; never work around it:",
            *bad[:20],
            sep="\n- ",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
