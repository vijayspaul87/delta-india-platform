"""Did a strategy's LIVE settings also make money on older prices? The weekly tune-up backtests
them on the last 180 days (the months they were tuned on) and on up to two years before that;
this module says what the two mean, for the Strategies page, the weekly summary and Jarvis.

A strategy that only made money lately was probably fitted to those months. It says so and
decides nothing: pausing stays the owner's (or Jarvis's safe `pause_strategy`). Rules only, no AI.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from engine.strategies.mtf import MtfParams
from engine.strategies.registry import SCHEMAS, strategy_name

MIN_TRADES = 30
SIZE = ("risk_pct", "max_contracts")  # results are in R: size does not change them
LIVE = ("live_small", "live")
WORDS = {
    "held": "held on older prices",
    "lost": "lost on older prices",
    "fading": "lost lately",
    "few": "too few older trades",
    "unknown": "not checked on older prices",
}


def key(p: MtfParams) -> str:
    """The settings a result belongs to, without the size."""
    return json.dumps(
        {k: v for k, v in asdict(p).items() if k not in SIZE}, sort_keys=True, default=str
    )


def verdict(base: dict[str, Any]) -> str:
    old = base.get("older") or {}
    a = base.get("all") or {}
    if not old or old.get("days", 0) == 0:
        return "unknown"
    if old["trades"] < MIN_TRADES:
        return "few"
    if old["avg_r"] <= 0:
        return "lost"
    return "held" if (a.get("avg_r") or 0) > 0 else "fading"


async def latest(pool: Any) -> dict[str, dict[str, Any]]:
    """{strategy: {verdict, words, recent, older, ts, stale}} for every strategy with settings.
    `stale`: the live settings changed since the test."""
    from engine.analysis.tuneup import _saved_params

    rows = await pool.fetch(
        "SELECT s.name, s.state, s.paused, s.params, t.ts, t.days, t.base FROM strategies s"
        " LEFT JOIN LATERAL (SELECT ts, days, base FROM strategy_tuneups WHERE strategy = s.name"
        " ORDER BY ts DESC LIMIT 1) t ON true WHERE s.name = ANY($1::text[]) ORDER BY s.name",
        list(SCHEMAS),
    )
    out = {}
    for r in rows:
        raw = r["base"]
        base = json.loads(raw) if isinstance(raw, str | bytes) else raw or {}
        v, a, old = verdict(base), base.get("all") or {}, base.get("older") or {}
        stale = v != "unknown" and base.get("tested") != key(_saved_params(r["name"], r["params"]))
        out[r["name"]] = {
            "verdict": v,
            "words": WORDS[v],
            "recent": {"days": r["days"], "trades": a.get("trades"), "avg_r": a.get("avg_r")},
            "older": {k: old.get(k) for k in ("days", "trades", "avg_r", "max_dd_pct")},
            "ts": r["ts"],
            "stale": stale,
            "real_money": r["state"] in LIVE and not r["paused"],
        }
    return out


def line(name: str, x: dict[str, Any]) -> str:
    if x["verdict"] == "unknown":
        return f"{strategy_name(name)}: {x['words']} yet"
    o, r = x["older"], x["recent"]
    return (
        f"{strategy_name(name)}: {x['words']}: {o['avg_r'] or 0:+.2f}R a trade over {o['trades']}"
        f" trades in the {o['days']} days before, {r['avg_r'] or 0:+.2f}R over {r['trades']} in the"
        f" last {r['days']}" + (" (settings changed since this test)" if x["stale"] else "")
    )


def warnings(rows: dict[str, dict[str, Any]]) -> list[str]:
    """The strategies that trade real money although they lost on older prices."""
    return [
        line(n, x) for n, x in rows.items()
        if x["real_money"] and x["verdict"] == "lost" and not x["stale"]
    ]  # fmt: skip


def text(rows: dict[str, dict[str, Any]]) -> str:
    """For Jarvis."""
    lines = ["Live settings on older prices (R after fees, past results):"]
    lines += [
        f"- {line(n, x)}{' [TRADES REAL MONEY]' if x['real_money'] else ''}"
        for n, x in rows.items()
    ]
    return "\n".join(lines)
