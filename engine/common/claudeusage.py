"""How much of the owner's Claude plan the app is using (shown instead of a dollar spend when
the AI runs on the plan, engine/common/claudecli.py).

Every `claude -p` run streams its events (`--output-format stream-json`). Its `rate_limit_event`
carries the plan's usage windows from the API's headers: per window, the fraction used
(`utilization`, 0-1), when it resets (`resetsAt`, unix seconds) and a status (allowed,
allowed_warning, rejected). The last one seen and today's call / token counts are kept in Redis,
which every AI service (api, reviewer, jarvis) shares. Never anything that identifies the
account: only numbers, window names and statuses.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger(__name__)

LIMITS_KEY = "ai:plan:limits"
DAY_KEY = "ai:plan:day:"  # + YYYY-MM-DD (UTC)
NAMES = {
    "five_hour": "5h",
    "seven_day": "week",
    "seven_day_opus": "week (Opus)",
    "seven_day_sonnet": "week (Sonnet)",
}


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def windows(info: Any) -> list[dict[str, Any]]:
    """The usage windows in a rate_limit_info, wherever they sit: the info itself, a list or a
    mapping of windows. Each: name, used (0-100 %), resets_at (unix s), status."""
    out: list[dict[str, Any]] = []

    def one(d: dict[str, Any], key: str = "") -> None:
        used = _num(d.get("utilization"))
        if used is None:
            return
        kind = str(d.get("rateLimitType") or d.get("type") or d.get("window") or key or "plan")
        out.append(
            {
                "name": NAMES.get(kind, kind.replace("_", " ")),
                "used": round(max(0.0, used) * 100, 1),
                "resets_at": _num(d.get("resetsAt")),
                "status": str(d.get("status") or ""),
            }
        )

    def walk(v: Any, key: str = "", depth: int = 0) -> None:
        if depth > 3:
            return
        if isinstance(v, dict):
            one(v, key)
            for k, x in v.items():
                if isinstance(x, dict | list):
                    walk(x, str(k), depth + 1)
        elif isinstance(v, list):
            for x in v:
                walk(x, key, depth + 1)

    walk(info)
    seen: dict[str, dict[str, Any]] = {}
    for w in out:  # the same window can be named twice (top level and in a list)
        seen[w["name"]] = w
    return list(seen.values())


def from_stream(lines: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last rate_limit_event's windows, or None when the run sent none."""
    info = None
    for ev in lines:
        if ev.get("type") == "rate_limit_event":
            info = ev.get("rate_limit_info") or ev.get("info") or ev
    if info is None:
        return None
    ws = windows(info)
    status = str(info.get("status") or "") if isinstance(info, dict) else ""
    return {"windows": ws, "status": status, "seen_at": time.time()} if ws or status else None


def day_key(now: datetime | None = None) -> str:
    return DAY_KEY + (now or datetime.now(UTC)).strftime("%Y-%m-%d")


async def record(redis: Any, result: dict[str, Any], limits: dict[str, Any] | None) -> None:
    """One run: today's counts, and the plan's windows when the run sent them."""
    u = result.get("usage") or {}
    key = day_key()
    pipe = redis.pipeline(transaction=False)
    pipe.hincrby(key, "calls", 1)
    pipe.hincrby(key, "input", int(u.get("input_tokens") or 0))
    pipe.hincrby(key, "output", int(u.get("output_tokens") or 0))
    pipe.hincrby(key, "cache_read", int(u.get("cache_read_input_tokens") or 0))
    pipe.hincrbyfloat(key, "api_usd", float(result.get("total_cost_usd") or 0))
    pipe.expire(key, 8 * 86400)
    if limits:
        pipe.set(LIMITS_KEY, json.dumps(limits), ex=7 * 86400)
    await pipe.execute()


async def read(redis: Any, now: float | None = None) -> dict[str, Any]:
    """What the screen and Jarvis show: the windows (a window past its reset reads 0 %), the
    busiest one, and today's calls / tokens / what they would have cost on the API."""
    now = now or time.time()
    raw = await redis.get(LIMITS_KEY)
    lim = json.loads(raw) if raw else {}
    ws = []
    for w in lim.get("windows") or []:
        w = dict(w)
        if w.get("resets_at") and w["resets_at"] < now:
            w["used"], w["status"] = 0.0, "reset"
        ws.append(w)
    day = await redis.hgetall(day_key())

    def g(k: str) -> float:
        v = day.get(k.encode()) if isinstance(next(iter(day), b""), bytes) else day.get(k)
        return float(v or 0)

    top = max(ws, key=lambda w: w["used"], default=None)
    return {
        "windows": ws,
        "top": top,
        "seen_at": lim.get("seen_at"),
        "today": {
            "calls": int(g("calls")),
            "input": int(g("input")),
            "output": int(g("output")),
            "cache_read": int(g("cache_read")),
            "api_usd": round(g("api_usd"), 2),
        },
    }


def text(u: dict[str, Any]) -> str:
    """One line for Jarvis's health check."""
    ws = ", ".join(f"{w['name']} {w['used']:g}% used" for w in u.get("windows") or [])
    t = u.get("today") or {}
    head = f"Claude plan usage: {ws}" if ws else "Claude plan usage: no window reported yet"
    return (
        f"{head}; today {t.get('calls', 0)} calls, "
        f"{(t.get('input', 0) + t.get('output', 0)) / 1000:.0f}k tokens "
        f"(~${t.get('api_usd', 0):.2f} if it were the API)"
    )
