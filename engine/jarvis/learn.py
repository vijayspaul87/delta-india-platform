"""How Jarvis learns (docs/JARVIS.md §5): patterns are checked against later trades, by code.

A pattern can carry a `check` the code understands (CHECK_SCHEMA): which trades it is about
(strategy, symbol, setup, side, hours of the day in UTC) and what it expects of them (they
lose / they win). Every night `update_all` counts the matching trades closed since the pattern
was saved: samples, and how many agreed. Confidence = (agree + 1) / (samples + 2): it starts at
0.5 and moves with the evidence. At PROMOTE (0.7) with MIN_RULE (20) samples a pattern becomes
a rule; under RETIRE (0.3) with MIN_RETIRE (10) samples it is retired. A pattern without a check
stays a note-like pattern at 0.5 (it can still be recalled).

`core_text` is what every thought starts with: the rules, the strongest patterns and the
latest mistakes, cut to CORE_CHARS (the rest is found with the recall tool).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

# setups of Jarvis's own book (book.py)
SETUPS = ("key_level_bounce", "key_level_break", "trend_pullback", "range", "momentum",
          "reversal", "other")  # fmt: skip
OLD = "autopilot"  # what a check saved without a strategy meant (that bot was removed)
PROMOTE, MIN_RULE = 0.7, 20
RETIRE, MIN_RETIRE = 0.3, 10
CORE_CHARS = 1800

CHECK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "How the code can check this pattern on later closed trades.",
    "properties": {
        "strategy": {"type": "string", "description": "bot_trades strategy; left out: every bot"},
        "symbol": {"type": "string", "enum": ["BTCUSD", "XAUTUSD"]},
        "setup": {"type": "string", "enum": list(SETUPS), "description": "setup in your own book"},
        "side": {"type": "string", "enum": ["buy", "sell"]},
        "hour_from": {"type": "integer", "minimum": 0, "maximum": 23, "description": "UTC"},
        "hour_to": {"type": "integer", "minimum": 0, "maximum": 23, "description": "UTC, incl."},
        "expect": {"type": "string", "enum": ["loses", "wins"]},
    },
    "required": ["expect"],
    "additionalProperties": False,
}


def clean(spec: Any) -> dict[str, Any] | None:
    """A valid check from what the model sent, or None (unknown keys and values dropped)."""
    if not isinstance(spec, dict) or spec.get("expect") not in ("loses", "wins"):
        return None
    out: dict[str, Any] = {"expect": spec["expect"]}
    props = CHECK_SCHEMA["properties"]
    out["strategy"] = "all"
    for k in ("strategy", "symbol", "setup", "side"):
        v = spec.get(k)
        if isinstance(v, str) and v and ("enum" not in props[k] or v in props[k]["enum"]):
            out[k] = v[:40]
    for k in ("hour_from", "hour_to"):
        v = spec.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 23:
            out[k] = v
    if ("hour_from" in out) != ("hour_to" in out):
        out.pop("hour_from", None)
        out.pop("hour_to", None)
    return out


def confidence(samples: int, agree: int) -> float:
    return round((agree + 1) / (samples + 2), 4)


def verdict(conf: float, samples: int) -> str:
    if samples >= MIN_RULE and conf >= PROMOTE:
        return "rule"
    if samples >= MIN_RETIRE and conf < RETIRE:
        return "retired"
    return "pattern"


def describe(spec: dict[str, Any]) -> str:
    """Plain words: 'jarvis BTCUSD trend_pullback sells 06-09 UTC lose'."""
    parts = ["every bot" if (st := spec.get("strategy", OLD)) == "all" else st]
    parts += [spec[k] for k in ("symbol", "setup") if spec.get(k)]
    if spec.get("side"):
        parts.append({"buy": "buys", "sell": "sells"}[spec["side"]])
    else:
        parts.append("trades")
    if "hour_from" in spec:
        parts.append(f"{spec['hour_from']:02d}-{spec['hour_to']:02d} UTC")
    parts.append("lose" if spec["expect"] == "loses" else "win")
    return " ".join(parts)


async def evaluate(pool: Any, spec: dict[str, Any], since: Any) -> tuple[int, int]:
    """(samples, agree): closed trades matching the check since `since`."""
    rows = await pool.fetch(
        "SELECT r_mult FROM bot_trades WHERE closed_at >= $1 AND r_mult IS NOT NULL"
        " AND result IS DISTINCT FROM 'refused' AND ($2 = 'all' OR strategy = $2)"
        " AND ($3::text IS NULL OR symbol = $3)"
        " AND ($4::text IS NULL OR context->>'setup' = $4)"
        " AND ($5::text IS NULL OR side = $5)"
        " AND ($6::int IS NULL OR CASE WHEN $6::int <= $7::int"
        "   THEN extract(hour FROM opened_at AT TIME ZONE 'UTC') BETWEEN $6::int AND $7::int"
        "   ELSE extract(hour FROM opened_at AT TIME ZONE 'UTC') >= $6::int"
        "     OR extract(hour FROM opened_at AT TIME ZONE 'UTC') <= $7::int END)",
        since,
        spec.get("strategy", OLD),
        spec.get("symbol"),
        spec.get("setup"),
        spec.get("side"),
        spec.get("hour_from"),
        spec.get("hour_to"),
    )
    loses = spec["expect"] == "loses"
    agree = sum(1 for r in rows if (float(r["r_mult"]) < 0) == loses)
    return len(rows), agree


@dataclass
class Change:
    id: int
    text: str
    old: float
    new: float
    samples: int
    agree: int
    became: str  # pattern | rule | retired

    def line(self) -> str:
        what = {"rule": "became a RULE", "retired": "RETIRED (wrong)", "pattern": "updated"}
        return (
            f"#{self.id} {what[self.became]}: {self.text} ({self.agree} of {self.samples} trades"
            f" agreed; confidence {self.old:.2f} -> {self.new:.2f})"
        )


async def update_all(pool: Any) -> list[Change]:
    """Re-check every live pattern / rule that has a check. Returns what changed."""
    rows = await pool.fetch(
        "SELECT id, kind, text, check_spec, confidence, samples, created_at FROM jarvis_memory"
        " WHERE NOT retired AND kind IN ('pattern', 'rule') AND check_spec IS NOT NULL"
    )
    out = []
    for r in rows:
        raw = r["check_spec"]
        spec = clean(json.loads(raw) if isinstance(raw, str) else raw)
        if spec is None:
            continue
        n, agree = await evaluate(pool, spec, r["created_at"])
        conf = confidence(n, agree)
        became = verdict(conf, n)
        kind = "rule" if became == "rule" else "pattern"
        await pool.execute(
            "UPDATE jarvis_memory SET samples = $2, agree = $3, confidence = $4, kind = $5,"
            " retired = $6, last_checked = now(),"
            " promoted_at = CASE WHEN $5 = 'rule' THEN coalesce(promoted_at, now()) END,"
            " retired_at = CASE WHEN $6 THEN now() END WHERE id = $1",
            r["id"],
            n,
            agree,
            conf,
            kind,
            became == "retired",
        )
        old = float(r["confidence"])
        if n != r["samples"] or became != r["kind"]:
            out.append(Change(r["id"], r["text"], old, conf, n, agree, became))
    return out


async def core_text(pool: Any) -> str:
    """What every thought starts with: rules, strong patterns, recent mistakes and facts."""
    rows = await pool.fetch(
        "(SELECT id, kind, symbol, text, confidence, samples, agree FROM jarvis_memory"
        "  WHERE NOT retired AND kind = 'rule' ORDER BY confidence DESC LIMIT 8)"
        " UNION ALL (SELECT id, kind, symbol, text, confidence, samples, agree FROM jarvis_memory"
        "  WHERE NOT retired AND kind = 'fact' ORDER BY id DESC LIMIT 5)"
        " UNION ALL (SELECT id, kind, symbol, text, confidence, samples, agree FROM jarvis_memory"
        "  WHERE NOT retired AND kind = 'pattern' ORDER BY confidence DESC, id DESC LIMIT 6)"
        " UNION ALL (SELECT id, kind, symbol, text, confidence, samples, agree FROM jarvis_memory"
        "  WHERE NOT retired AND kind = 'mistake' ORDER BY id DESC LIMIT 4)"
    )
    if not rows:
        return ""
    lines = ["What you know so far (your memory; recall finds more):"]
    for r in rows:
        ev = f", {r['agree']} of {r['samples']} trades agreed" if r["samples"] else ""
        sym = f" {r['symbol']}" if r["symbol"] else ""
        lines.append(
            f"- #{r['id']} {r['kind']}{sym} ({float(r['confidence']):.2f}{ev}): {r['text']}"
        )
    out = ""
    for ln in lines:
        if len(out) + len(ln) + 1 > CORE_CHARS:
            break
        out += ln + "\n"
    return out.rstrip()
