"""The weekly Claude model check: which models the settings name are gone or being retired, and
which newer ones exist. A report only: stored, shown on the Weekly review page, one alert. It
never changes a setting; the owner moves to another model in `.env`.

The list comes from the Models API (free), which needs ANTHROPIC_API_KEY: `claude -p` has no such
list. On the Claude plan alone the check still reports the models that failed as gone in the last
week (`model_switches`), and says that it could not look for newer ones.

Runs in the reviewer agent, not the setups agent: the setups container is kept without any Claude
key or token (infra/docker-compose.yml).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import anthropic

from engine.common import models, modelswitch
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS

WEEKDAY, AT_UTC = 5, (19, 30)  # Saturday 19:30 UTC = Sunday 01:00 IST, after the tune-up starts


def in_use(s: Settings) -> dict[str, list[str]]:
    """Each model that matters and what it is for: the settings, then the fallback chain."""
    out: dict[str, list[str]] = {}
    for task, m in models.tasks(s).items():
        out.setdefault(m, []).append(task)
    for m in models.CHAIN:
        out.setdefault(m, []).append("Fallback")
    return out


async def _listed(client: Any, names: list[str]) -> dict[str, Any]:
    """Every model the API knows, retired ones too, by id (and by the alias a setting uses)."""
    got = {
        m.id: m
        async for m in client.models.list(limit=1000, lifecycle=["active", "deprecated", "retired"])
    }
    for name in names:
        if name not in got:  # maybe an alias of a dated id
            try:
                got[name] = await client.models.retrieve(name)
            except anthropic.NotFoundError as e:
                if not modelswitch.is_gone(e):
                    raise
    return got


async def build(pool: Any, s: Settings, client: Any = None) -> dict[str, Any]:
    """The report. Raises the API's error when the list cannot be read."""
    used = in_use(s)
    gone: set[str] = {
        r["from_model"] for r in await modelswitch.recent(pool, 7) if r["from_model"] in used
    }
    retiring: list[dict[str, Any]] = []
    newer: list[dict[str, Any]] = []
    if client is None and s.anthropic_api_key:
        client = anthropic.AsyncAnthropic(api_key=s.anthropic_api_key, timeout=30.0)
    if client is not None:
        known = await _listed(client, list(used))
        for name, what in used.items():
            m = known.get(name)
            if m is None or m.lifecycle == "retired":
                gone.add(name)
            elif m.lifecycle == "deprecated":
                on = f"{m.retires_at:%Y-%m-%d}" if m.retires_at else None
                retiring.append({"model": name, "tasks": what, "on": on})
        oldest: dict[str, tuple[int, int]] = {}  # per family, the oldest model a setting names
        for name in models.tasks(s).values():
            f, v = models.family(name), models.version(name)
            oldest[f] = min(oldest.get(f, v), v)
        for m in known.values():
            f = models.family(m.id)
            if f in oldest and m.lifecycle == "active" and models.version(m.id) > oldest[f]:
                newer.append({"model": m.id, "name": m.display_name, "family": f})
    return {
        "listed": client is not None,
        "gone": [{"model": m, "tasks": what} for m, what in used.items() if m in gone],
        "retiring": retiring,
        "newer": sorted(newer, key=lambda x: str(x["model"])),
    }


def report_text(r: dict[str, Any]) -> str:
    out = [f"- GONE: {x['model']} ({', '.join(x['tasks'])}). The next model of the chain answers"
           " instead." for x in r["gone"]]  # fmt: skip
    out += [f"- Being retired{' on ' + x['on'] if x['on'] else ''}: {x['model']}"
            f" ({', '.join(x['tasks'])})." for x in r["retiring"]]  # fmt: skip
    out += [f"- Newer model available: {x['name']} ({x['model']})." for x in r["newer"]]
    if not r["listed"]:
        out.append(
            "- Newer or retiring models were not checked: the model list needs an API key"
            " (ANTHROPIC_API_KEY), the Claude plan does not offer it."
        )
        if not r["gone"]:
            out.append("- No model failed as gone in the last 7 days.")
    elif not out:
        out.append("- Every model in use is available and none is newer.")
    return "\n".join(out)


async def weekly(pool: Any, bus: Any, s: Settings, client: Any = None) -> dict[str, Any]:
    """Build the report, store it, send one alert. Changes no setting."""
    r = await build(pool, s, client)
    await pool.execute("INSERT INTO model_checks (report) VALUES ($1::jsonb)", json.dumps(r))
    act = bool(r["gone"] or r["retiring"])
    await bus.publish_json(ALERTS, "models.weekly", {
        "severity": "important" if act else "info", "agent": "models:weekly",
        "title": "Claude models: " + ("one needs a decision" if act else "weekly check"),
        "note": f"{report_text(r)}\nNothing was changed: you choose the models (.env).",
    })  # fmt: skip
    return r


async def due(pool: Any, now: datetime) -> bool:
    if now.weekday() != WEEKDAY or (now.hour, now.minute) < AT_UTC:
        return False
    return not await pool.fetchval(
        "SELECT 1 FROM model_checks WHERE ts > now() - interval '6 days' LIMIT 1"
    )


async def status(pool: Any, s: Settings) -> dict[str, Any]:
    """For the Weekly review page and Jarvis: what each task uses, the chain, recent switches,
    the last check."""
    row = await pool.fetchrow("SELECT ts, report FROM model_checks ORDER BY ts DESC LIMIT 1")
    rep = row["report"] if row else None
    rep = json.loads(rep) if isinstance(rep, str) else rep
    return {
        "tasks": [{"task": t, "model": m} for t, m in models.tasks(s).items()],
        "chain": list(models.CHAIN),
        "switches": await modelswitch.recent(pool),
        "check": {"ts": row["ts"], "text": report_text(rep), **rep} if row and rep else None,
    }


def status_text(st: dict[str, Any]) -> str:
    out = ["Model each task is set to (only the owner changes these, in .env):"]
    out += [f"- {t['task']}: {t['model']}" for t in st["tasks"]]
    out.append(f"When a model is gone, the next of these answers: {' -> '.join(st['chain'])}")
    out.append("Switches in the last 30 days:")
    out += [f"- {x['ts']:%d %b %H:%M} UTC {x['task']}: {x['from_model']} -> {x['to_model']}"
            f" ({x['reason'][:120]})" for x in st["switches"]] or ["- none"]  # fmt: skip
    c = st["check"]
    out.append(f"Weekly model check, {c['ts']:%d %b}:\n{c['text']}" if c
               else "The weekly model check has not run yet (Sundays 01:00 IST).")  # fmt: skip
    return "\n".join(out)
