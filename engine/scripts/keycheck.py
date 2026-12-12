"""Check the shape of the Delta API keys without revealing them (no network calls).

Diagnoses "Signature Mismatch": prints, for each key and secret, its length, whether it has
whitespace, quotes or other unexpected characters, and whether the trade key is the read
key. Never prints a key or secret, only lengths and the last 4 characters of the API keys.

    python -m engine.scripts.keycheck            # what this process sees (env, then .env)
"""

from __future__ import annotations

import os
import string
import sys

from engine.common.secrets import _load_env_with_dotenv

_OK = set(string.ascii_letters + string.digits)
NAMES = (
    "DELTA_READ_API_KEY",
    "DELTA_READ_API_SECRET",
    "DELTA_TRADE_API_KEY",
    "DELTA_TRADE_API_SECRET",
)


def describe(name: str, raw: str) -> list[str]:
    """Problems with one value; empty when it looks like a plain alphanumeric key."""
    problems = []
    if raw != raw.strip():
        problems.append("leading/trailing whitespace (stripped when loaded)")
    v = raw.strip()
    if "\r" in raw:
        problems.append("Windows line ending (\\r)")
    if v[:1] in "\"'" or v[-1:] in "\"'":
        problems.append("quote characters at the ends")
    odd = sorted({c for c in v.strip("\"'") if c not in _OK})
    if odd:
        shown = ", ".join("space" if c == " " else repr(c) for c in odd)
        problems.append(f"unexpected characters: {shown}")
    if "$" in v:
        problems.append("contains '$' (Docker may substitute it)")
    return problems


def main() -> int:
    env = _load_env_with_dotenv()
    exit_code = 0
    for name in NAMES:
        raw = env.get(name, "")
        if not raw.strip():
            print(f"{name}: not set")
            continue
        where = "environment" if name in os.environ else ".env"
        tail = f", ends ...{raw.strip()[-4:]}" if name.endswith("_KEY") else ""
        print(f"{name}: length {len(raw.strip())}{tail} (from {where})")
        for p in describe(name, raw):
            exit_code = 1
            print(f"    problem: {p}")
    rk, tk = env.get(NAMES[0], "").strip(), env.get(NAMES[2], "").strip()
    rs, ts = env.get(NAMES[1], "").strip(), env.get(NAMES[3], "").strip()
    if rk and tk and rk == tk:
        print("note: the trade key is the same key as the read key")
        if rs != ts:
            exit_code = 1
            print("    problem: same key but different secrets; one of them is wrong")
    if ts and ts in (rk, tk):
        exit_code = 1
        print("problem: a secret equals an API key (key and secret swapped?)")
    if exit_code == 0:
        print("Shapes look fine. If Delta still says Signature Mismatch, the secret does not")
        print("belong to that key: make a new key and copy its secret exactly once.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
