"""The paper tuner: once a day, the strategies in the paper state improve their own PAPER
settings. The live settings (strategies.params) are never written here; they change only when
the owner approves a card (the weekly tune-up, tuneup.py, or a proven paper setting,
papertolive.py).

The same knob search and the same rule as the weekly tune-up, run on the paper settings: a
variant is taken only when it has at least MIN_TRADES trades, gains at least MIN_GAIN R per trade
after fees, beats the paper settings now in BOTH halves of the window and does not deepen the
drawdown beyond DD_SLACK (tuneup.passes), and then also beats them on older prices, up to two years
back (tuneup.check_older; no older candles: no change). One knob, at most one change per strategy
per day (the table enforces it). A change that was undone is not tried again for BAN_DAYS.

Every change is a row in paper_tuning_log with the settings before and after and the numbers;
`undo` puts the settings from before back. Rules only, no AI; runs in the setups agent.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from engine.analysis import papertolive, tuneup
from engine.strategies.registry import SCHEMAS, InvalidParams, strategy_name, validate

log = logging.getLogger(__name__)

AT_UTC = (20, 30)  # 02:00 IST, after the weekly tune-up has started on its night
BAN_DAYS = 30  # an undone change is not made again for this long


def load(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str | bytes) else v


def winners(
    name: str, symbol: str, res: dict[str, Any], banned: set[tuple[str, Any]]
) -> list[dict[str, Any]]:
    """The variants that pass every rule on the window, are allowed by the strategy's form and
    were not undone lately, best first. Older prices decide next (tuneup.first_that_holds)."""
    out = []
    for r in res["tried"]:
        if not tuneup.passes(res["base"], r) or (r["knob"], r["to"]) in banned:
            continue
        try:
            validate(name, {r["knob"]: r["to"]}, [symbol])
        except InvalidParams:
            continue
        out.append(r)
    return sorted(out, key=lambda r: -r["gain"])


async def _banned(pool: Any, name: str, now: datetime) -> set[tuple[str, Any]]:
    rows = await pool.fetch(
        "SELECT evidence FROM paper_tuning_log WHERE strategy = $1 AND undone"
        " AND undone_at > $2::timestamptz - make_interval(days => $3)",
        name, now, BAN_DAYS,
    )  # fmt: skip
    return {(e["best"]["knob"], e["best"]["to"]) for e in (load(r["evidence"]) for r in rows)}


async def _apply(pool: Any, name: str, before: dict[str, Any], after: dict[str, Any],
                 evidence: dict[str, Any], now: datetime) -> int | None:  # fmt: skip
    """Write the paper settings and the log row together; None when the strategy left the paper
    state, its paper settings changed meanwhile, or it already had its change today."""
    async with pool.acquire() as con, con.transaction():
        cur = await con.fetchval(
            "SELECT 1 FROM strategies WHERE name = $1 AND state = 'paper'"
            " AND paper_params = $2::jsonb FOR UPDATE",
            name, json.dumps(before),
        )  # fmt: skip
        if cur is None:
            return None
        lid = await con.fetchval(
            "INSERT INTO paper_tuning_log (strategy, ts, before, after, evidence)"
            " VALUES ($1, $2, $3::jsonb, $4::jsonb, $5::jsonb) ON CONFLICT DO NOTHING RETURNING id",
            name, now, json.dumps(before), json.dumps(after), json.dumps(evidence),
        )  # fmt: skip
        if lid is None:
            return None
        await con.execute(
            "UPDATE strategies SET paper_params = $2::jsonb, paper_updated_at = $3,"
            " paper_updated_by = 'paper tuner' WHERE name = $1",
            name, json.dumps(after), now,
        )  # fmt: skip
        return int(lid)


async def tune_one(pool: Any, name: str, now: datetime) -> dict[str, Any]:
    """Test one paper strategy and take the winner. {strategy, verdict, note, change}."""
    out: dict[str, Any] = {"strategy": name, "verdict": "keep", "note": "", "change": None}
    if await pool.fetchval(
        "SELECT 1 FROM paper_tuning_log WHERE strategy = $1"
        " AND (ts AT TIME ZONE 'UTC')::date = ($2::timestamptz AT TIME ZONE 'UTC')::date",
        name, now,
    ):  # fmt: skip
        return out | {"note": "already changed today"}
    row = await pool.fetchrow("SELECT params, paper_params FROM strategies WHERE name = $1", name)
    before = load(row["paper_params"]) or {}
    current = before or load(row["params"]) or {}  # empty: the runner uses `params` too
    p = tuneup._saved_params(name, current)
    one_min, span, start = await tuneup.load_window(pool, p.symbol, now, tuneup.DAYS)
    if span < tuneup.MIN_DAYS:
        need = tuneup.MIN_DAYS + tuneup.WARM_DAYS
        return out | {"verdict": "no_data", "note": f"needs {need} days of {p.symbol} candles"}
    res = await asyncio.to_thread(tuneup.tune, one_min, p, start)
    n = res["base"]["all"]["trades"]
    if n < tuneup.MIN_TRADES:
        return out | {"verdict": "too_few", "note": f"only {n} trades in {span} days"}
    good = winners(name, p.symbol, res, await _banned(pool, name, now))
    best, no = await tuneup.first_that_holds(pool, p.symbol, p, good, start, now)
    if best is None and no is not None:
        return out | {"verdict": "no_data" if no["older"]["missing"] else "keep",
                      "note": tuneup.refused(no, span)}  # fmt: skip
    if best is None:
        avg = res["base"]["all"]["avg_r"]
        return out | {"note": f"no setting beat the paper ones in both halves ({avg:+.2f}R now)"}
    title, why = tuneup.explain(name, {"base": res["base"], "best": best}, span)
    evidence = {"days": span, "base": res["base"], "best": best,
                "title": title.removeprefix("Tune "), "why": why}  # fmt: skip
    lid = await _apply(pool, name, before, {**current, best["knob"]: best["to"]}, evidence, now)
    if lid is None:
        return out | {"note": "changed by someone else meanwhile: left alone"}
    return out | {"verdict": "changed", "note": f"{evidence['title']}. {why}", "change": lid}


async def daily(
    pool: Any, now: datetime | None = None, bus: Any = None
) -> list[dict[str, Any]] | None:
    """The day's pass over every strategy in the paper state, then the cards for paper settings
    that proved themselves (papertolive); None when it already ran."""
    now = now or datetime.now(UTC)
    day = now.astimezone(UTC).date()
    if not await pool.fetchval(
        "INSERT INTO paper_tuning_runs (day, ts) VALUES ($1, $2) ON CONFLICT DO NOTHING"
        " RETURNING 1",
        day, now,
    ):  # fmt: skip
        return None
    rows = await pool.fetch(
        "SELECT name FROM strategies WHERE state = 'paper' AND NOT paused ORDER BY name"
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        if r["name"] not in SCHEMAS:
            continue  # no settings form, nothing to tune
        try:
            out.append(await tune_one(pool, r["name"], now))
        except Exception as e:
            log.exception("paper tuning failed", extra={"strategy": r["name"]})
            out.append({"strategy": r["name"], "verdict": "failed", "note": str(e)[:200],
                        "change": None})  # fmt: skip
    try:
        for x in await papertolive.propose(pool, bus, now):
            log.info("paper to live", extra=x)
    except Exception:
        log.exception("copy-to-live check failed")
    failed = any(x["verdict"] == "failed" for x in out)
    await pool.execute(
        "UPDATE paper_tuning_runs SET status = $2, results = $3::jsonb WHERE day = $1",
        day, "failed" if failed else "done", json.dumps(out),
    )  # fmt: skip
    return out


async def _swap(pool: Any, log_id: int, actor: str, *, undone: bool) -> tuple[bool, str]:
    async with pool.acquire() as con, con.transaction():
        r = await con.fetchrow("SELECT * FROM paper_tuning_log WHERE id = $1 FOR UPDATE", log_id)
        if r is None:
            return False, f"No paper change #{log_id}."
        title = load(r["evidence"]).get("title", r["strategy"])
        if r["undone"] is undone:
            return False, f"Already undone: {title}." if undone else f"Already in place: {title}."
        now_, to = (r["after"], r["before"]) if undone else (r["before"], r["after"])
        done = await con.fetchval(
            "UPDATE strategies SET paper_params = $2::jsonb, paper_updated_at = now(),"
            " paper_updated_by = $4 WHERE name = $1 AND paper_params = $3::jsonb RETURNING 1",
            r["strategy"], to, now_, actor,
        )  # fmt: skip
        if done is None:
            return False, (
                f"{strategy_name(r['strategy'])}'s paper settings changed again since; nothing"
                " undone (undo the newer change first)."
            )
        await con.execute(
            "UPDATE paper_tuning_log SET undone = $2, undone_at = CASE WHEN $2 THEN now() END,"
            " undone_by = CASE WHEN $2 THEN $3::text END WHERE id = $1",
            log_id, undone, actor,
        )  # fmt: skip
    return True, f"{'Undone' if undone else 'Put back'}: {title} (paper settings only)."


async def undo(pool: Any, log_id: int, actor: str) -> tuple[bool, str]:
    """(done, what happened): the paper settings from before the change, if they are still as
    the change left them. The live settings are not touched."""
    return await _swap(pool, log_id, actor, undone=True)


async def redo(pool: Any, log_id: int, actor: str) -> tuple[bool, str]:
    """Take an undo back (the Jarvis screen's Undo on Jarvis's own paper_undo)."""
    return await _swap(pool, log_id, actor, undone=False)


async def changes(pool: Any, days: int = 7, limit: int = 100) -> list[dict[str, Any]]:
    """The paper changes of the last `days`, newest first, with the evidence."""
    rows = await pool.fetch(
        "SELECT l.*, l.after = s.paper_params AS current FROM paper_tuning_log l"
        " LEFT JOIN strategies s ON s.name = l.strategy"
        " WHERE l.ts > now() - make_interval(days => $1) ORDER BY l.ts DESC, l.id DESC LIMIT $2",
        days, limit,
    )  # fmt: skip
    return [
        dict(r) | {k: load(r[k]) for k in ("before", "after", "evidence")}
        | {"name": strategy_name(r["strategy"]), "can_undo": bool(r["current"]) and not r["undone"]}
        for r in rows
    ]  # fmt: skip


async def last_run(pool: Any) -> dict[str, Any] | None:
    r = await pool.fetchrow("SELECT * FROM paper_tuning_runs ORDER BY day DESC LIMIT 1")
    return dict(r) | {"results": load(r["results"])} if r else None


async def suggestions(pool: Any) -> list[dict[str, Any]]:
    """The cards for LIVE settings (weekly tune-up, copy to live) that wait. Read-only: approving
    one goes through the Strategies route (POST /jarvis/proposals/{id}/approve)."""
    rows = await pool.fetch(
        "SELECT p.id, p.ts, p.symbol AS strategy, p.title, p.why, p.args, p.expires_at, s.state"
        " FROM jarvis_proposals p LEFT JOIN strategies s ON s.name = p.symbol"
        " WHERE p.kind = 'strategy_params' AND p.status = 'pending' AND p.expires_at > now()"
        " ORDER BY p.id DESC"
    )
    return [dict(r) | {"args": load(r["args"]), "name": strategy_name(r["strategy"])} for r in rows]


def changes_text(
    rows: list[dict[str, Any]], run: dict[str, Any] | None, waiting: list[dict[str, Any]]
) -> str:
    """For Jarvis: the changes with their numbers, what the last pass said, and the live
    suggestions waiting for the owner."""
    lines = [
        f"- #{r['id']} {r['ts']:%d %b} {r['evidence']['title']}"
        f"{' (UNDONE)' if r['undone'] else ''}: {r['evidence']['why']}"
        for r in rows
    ] or ["- none"]
    if run is None:
        lines.append("The tuner has not run yet (every night, 02:00 IST).")
    else:
        kept = "; ".join(
            f"{strategy_name(x['strategy'])}: {x['verdict']}" for x in run["results"]
        )  # fmt: skip
        lines.append(f"Last pass {run['ts']:%d %b} ({run['status']}): "
                     f"{kept or 'no strategy is in the paper state'}.")  # fmt: skip
        lines += [
            f"- {strategy_name(x['strategy'])}: {x['note']}"
            for x in run["results"]
            if "not taken" in (x.get("note") or "")
        ]
    cards = "; ".join(f"card #{w['id']} {w['title']}" for w in waiting) or "none"
    lines.append(f"Live suggestions waiting for the owner (Weekly review page): {cards}")
    return "\n".join(lines)
