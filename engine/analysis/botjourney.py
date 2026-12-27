"""Where each bot is in its loop, and everything done to its settings.

The loop (owner, 2026-12-27: "show in what phase our bots are"): Trade on paper -> Check (the
nightly test, papertuner.py) -> Improve (a paper setting changed) -> Prove (the new setting's own
paper trades, papertolive.py) -> Trade again. The phase is read from the records, never guessed:

- off:     paused or not in a trading state
- prove:   a card for its live settings waits for the owner, or its paper settings differ from live
- improve: the paper settings changed less than a day ago and nothing traded on them yet
- check:   the nightly pass is running now
- trade:   collecting paper trades

The history joins the tuner's changes (paper_tuning_log), the settings saved by hand or through an
approved card, and bots switched on / off (audit_log), Jarvis's pauses (jarvis_changes). A change of
the paper settings carries how the paper trades went between the change before and it, and since it:
whether it helped, once both sides have ENOUGH trades. Read-only, rules only, no AI.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import papertolive, papertuner, tuneup
from engine.analysis.qualitybook import NOT_A_TRADE
from engine.strategies.registry import KEPT, SCHEMAS, strategy_name

ENOUGH = 10  # closed paper trades on each side before a change is called better or worse
JUDGE = 30  # closed paper trades before a bot is judged (the quality book's MIN_TRADES)
FRESH = timedelta(days=1)
DAYS = 365
LIVE = ("live", "live_small")
STATES = {"paper": "paper", "live": "live", "live_small": "small live", "research": "off",
          "backtested": "off", "disabled": "off"}  # fmt: skip


def result(rs: list[float]) -> dict[str, Any]:
    n = len(rs)
    return {"trades": n, "avg_r": round(sum(rs) / n, 3) if n else None}


def helped(before: dict[str, Any], since: dict[str, Any]) -> str:
    """early / better / worse / same: how the paper trades went after a change."""
    if before["trades"] < ENOUGH or since["trades"] < ENOUGH:
        return "early"
    d = since["avg_r"] - before["avg_r"]
    return "better" if d > tuneup.MIN_GAIN else "worse" if d < -tuneup.MIN_GAIN else "same"


def _who(actor: str | None) -> str:
    a = actor or ""
    return "you" if a.startswith(("user:", "device:")) else "Jarvis" if "jarvis" in a else a


def _diff(name: str, before: Any, after: Any) -> str:
    """What changed between two saved settings, in the form's words ("" = nothing)."""
    a, b = papertuner.load(before) or {}, papertuner.load(after) or {}
    if name not in SCHEMAS:
        return ""
    fields, defaults = SCHEMAS[name]
    labels = {f["key"]: f["label"] for f in fields}
    a, b = {**defaults, **a}, {**defaults, **b}
    return ", ".join(
        f"{tuneup.WORDS.get(k) or labels.get(k, k)} {a.get(k)} -> {b[k]}"
        for k in b
        if a.get(k) != b[k]
    )


async def _history(pool: Any, names: list[str], since: datetime) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {n: [] for n in names}
    for r in await pool.fetch(
        "SELECT l.*, l.after = s.paper_params AS current FROM paper_tuning_log l"
        " LEFT JOIN strategies s ON s.name = l.strategy"
        " WHERE l.strategy = ANY($1::text[]) AND l.ts > $2",
        names, since,
    ):  # fmt: skip
        ev = papertuner.load(r["evidence"])
        title = str(ev.get("title", "")).split(": ", 1)[-1]  # the bot's name is above the list
        out[r["strategy"]].append({
            "ts": r["ts"], "kind": "tuned", "scope": "paper", "who": "the app",
            "title": title, "why": ev.get("why", ""), "log_id": r["id"], "undone": r["undone"],
            "undone_at": r["undone_at"], "undone_by": _who(r["undone_by"]) if r["undone"] else None,
            "can_undo": bool(r["current"]) and not r["undone"],
        })  # fmt: skip
    for r in await pool.fetch(
        "SELECT ts, actor, action, target, details FROM audit_log WHERE target = ANY($1::text[])"
        " AND action = ANY(ARRAY['api.strategy_params', 'api.strategy_paper_params',"
        " 'api.strategy_state']) AND ts > $2",
        names, since,
    ):  # fmt: skip
        d = papertuner.load(r["details"]) or {}
        row = {"ts": r["ts"], "who": _who(r["actor"]), "why": "", "undone": False}
        if r["action"] == "api.strategy_state":
            old = d.get("before") or {}
            now = {**old, **(d.get("after") or {})}
            if now == old:
                continue
            state = STATES.get(str(now.get("state")), str(now.get("state")))
            title = "Paused" if now.get("paused") else f"Switched on: {state}"
            if state == "off" and not now.get("paused"):
                title = "Switched off"
            out[r["target"]].append(row | {"kind": "state", "scope": "", "title": title})
            continue
        what = _diff(r["target"], d.get("before"), d.get("after"))
        if what:
            scope = "paper" if r["action"] == "api.strategy_paper_params" else "live"
            out[r["target"]].append(row | {"kind": "saved", "scope": scope, "title": what})
    for r in await pool.fetch(
        "SELECT ts, symbol, summary FROM jarvis_changes WHERE tool = 'pause_strategy'"
        " AND symbol = ANY($1::text[]) AND ts > $2",
        names, since,
    ):  # fmt: skip
        out[r["symbol"]].append({
            "ts": r["ts"], "kind": "state", "scope": "", "who": "Jarvis", "title": "Paused",
            "why": r["summary"].split(": ", 1)[-1], "undone": False,
        })  # fmt: skip
    for rows in out.values():
        rows.sort(key=lambda x: x["ts"], reverse=True)
    return out


def score(rows: list[dict[str, Any]], trades: list[tuple[datetime, float]]) -> None:
    """Add `before`, `since` and `helped` to every change of the paper settings. A trade belongs
    to the settings it was opened with."""
    mine = [x for x in rows if x["scope"] == "paper"]
    edges = sorted([x["ts"] for x in mine] + [x["undone_at"] for x in mine if x.get("undone_at")])
    for x in mine:
        start = max((e for e in edges if e < x["ts"]), default=None)
        end = min((e for e in edges if e > x["ts"]), default=None)
        x["before"] = result(
            [r for at, r in trades if at < x["ts"] and (start is None or at >= start)]
        )
        x["since"] = result([r for at, r in trades if at >= x["ts"] and (end is None or at < end)])
        x["helped"] = helped(x["before"], x["since"])


async def board(pool: Any, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    names = list(KEPT)
    rows = {
        r["name"]: r
        for r in await pool.fetch(
            "SELECT name, state, paused FROM strategies WHERE name = ANY($1::text[])", names
        )
    }
    hist = await _history(pool, names, now - timedelta(days=DAYS))
    runs = await pool.fetch(
        "SELECT ts, status, results FROM paper_tuning_runs WHERE ts > $1 ORDER BY day DESC",
        now - timedelta(days=30),
    )
    proof = {p["strategy"]: p for p in await papertolive.progress(pool)}
    cards = {s["strategy"]: s for s in await papertuner.suggestions(pool)}
    running = bool(runs) and runs[0]["status"] == "running" and now - runs[0]["ts"] < FRESH / 24
    trades: dict[str, list[tuple[datetime, float]]] = {n: [] for n in names}
    for t in await pool.fetch(
        "SELECT strategy, opened_at, r_mult FROM bot_trades WHERE mode = 'paper'"
        " AND strategy = ANY($1::text[]) AND r_mult IS NOT NULL AND closed_at IS NOT NULL"
        " AND NOT (coalesce(result, '') = ANY($2::text[]))",
        names, list(NOT_A_TRADE),
    ):  # fmt: skip
        trades[t["strategy"]].append((t["opened_at"], float(t["r_mult"])))

    bots = []
    for n in names:
        r, h, p, card = rows.get(n), hist[n], proof.get(n), cards.get(n)
        score(h, trades[n])
        all_ = result([x for _, x in trades[n]])
        tuned = n in SCHEMAS  # no settings form: nothing the tuner could change
        checks = [
            (run["ts"], x) for run in runs for x in papertuner.load(run["results"]) or []
            if x["strategy"] == n
        ]  # fmt: skip
        changed = [x for x in h if x["scope"] == "paper" and not x["undone"]]
        on = r is not None and not r["paused"] and r["state"] in ("paper", *LIVE)
        done, need = all_["trades"], JUDGE
        if not on:
            phase = "off"
        elif card:
            phase, done, need = "prove", 1, 1
        elif p and p["trades"] == 0 and changed and now - changed[0]["ts"] < FRESH:
            phase, done, need = "improve", 0, 1
        elif p:
            phase, done, need = "prove", p["trades"], p["need"]
        elif running and tuned:
            phase, done, need = "check", 0, 1
        else:
            phase = "trade"
        bots.append({
            "strategy": n, "name": strategy_name(n), "phase": phase, "done": done, "need": need,
            "live": on and r is not None and r["state"] in LIVE, "tuned": tuned, "paper": all_,
            "last_check": {"ts": checks[0][0], "verdict": checks[0][1]["verdict"],
                           "note": checks[0][1].get("note") or ""} if checks else None,
            "checks_30d": len(checks), "changes": len(changed),
            "last_change": changed[0]["ts"] if changed else None,
            "proof": {k: p[k] for k in ("what", "trades", "need", "avg_r")} if p else None,
            "card": {"id": card["id"], "title": card["title"]} if card else None,
            "history": h[:60],
        })  # fmt: skip
    month = now - timedelta(days=30)
    recent = [x for b in bots for x in b["history"] if x["ts"] > month]
    return {
        "bots": bots,
        "enough": ENOUGH,
        "nights_30d": len(runs),
        "tuned_30d": sum(x["kind"] == "tuned" and not x["undone"] for x in recent),
        "by_hand_30d": sum(x["kind"] == "saved" for x in recent),
        "live_30d": sum(x["scope"] == "live" for x in recent),
    }


PHASE = {
    "off": "switched off",
    "trade": "trading on paper",
    "check": "being tested now",
    "improve": "paper setting just changed",
    "prove": "proving its new paper setting",
}


def _res(x: dict[str, Any]) -> str:
    return f"{x['trades']} trades" + (f" {x['avg_r']:+.2f}R" if x["avg_r"] is not None else "")


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    lines = [
        f"Bot settings, last 30 days: {b['nights_30d']} nightly tests, {b['tuned_30d']} paper"
        f" changes by the app, {b['by_hand_30d']} saved by hand or by an approved card"
        f" ({b['live_30d']} of them live). The full history: Bot -> Overview."
    ]
    for x in b["bots"]:
        where = "the owner's OK is needed" if x["card"] else PHASE[x["phase"]]
        if x["phase"] in ("trade", "prove") and not x["card"]:
            where += f" ({x['done']} of {x['need']} trades)"
        lines.append(f"- {x['name']}: {where}; {_res(x['paper'])} on paper in all.")
        if not x["tuned"]:
            lines.append(
                "  The nightly tuner does not touch it; self-improvement tries its exits"
                " when the owner switches that on."
            )
        elif x["phase"] == "off":
            lines.append(
                "  Off: no paper trades and no nightly test, so its settings don't improve."
            )
        elif x["last_check"]:
            lines.append(f"  Last test {x['last_check']['ts']:%d %b}: {x['last_check']['note']}")
        for h in x["history"][:4]:
            line = f"  {h['ts']:%d %b} {h['who']}: {h['title']}"
            line += f" ({h['scope']})" if h["scope"] else ""
            if h["undone"]:
                line += " UNDONE"
            if h.get("since"):
                line += f"; before {_res(h['before'])}, since {_res(h['since'])}: {h['helped']}"
            lines.append(line)
    return "\n".join(lines)
