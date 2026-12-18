"""Jarvis in the app (docs/JARVIS.md): what it is doing now, the live behind-the-scenes feed,
its tasks and memory, and the owner's controls (ask, steer, write it up now, cancel).

Nothing here places, changes or cancels an order, and Jarvis's own tools only take risk away,
so no step-up. Asking queues a task for the jarvis agent (audited); it counts against
JARVIS_DAILY_USD like every other thought.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.state import latest_mark
from engine.jarvis import book, desk, learn
from engine.jarvis import changes as CH
from engine.jarvis import engine as E
from engine.jarvis import ideas as IDEAS
from engine.jarvis import tools as T

router = APIRouter(tags=["jarvis"])


class AskBody(BaseModel):
    text: str = Field(min_length=2, max_length=2000)


class SteerBody(BaseModel):
    text: str = Field(min_length=2, max_length=1000)


def _check(v: Any) -> str | None:
    """The plain-English test a memory is checked against nightly, if it has one."""
    if v is None:
        return None
    spec = json.loads(v) if isinstance(v, str) else v
    try:
        return learn.describe(spec) if isinstance(spec, dict) else None
    except (KeyError, TypeError, ValueError):
        return None


def _f(v: Any) -> float | None:
    return None if v is None else float(v)


def _detail(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _step(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"],
        "task_id": r["task_id"],
        "ts": r["ts"].isoformat(),
        "kind": r["kind"],
        "title": r["title"],
        "detail": _detail(r["detail"]),
        "cost_usd": _f(r["cost_usd"]),
    }


def _task(r: Any, full: bool = False) -> dict[str, Any]:
    out = {
        "id": r["id"],
        "created_at": r["created_at"].isoformat(),
        "origin": r["origin"],
        "trigger": r["trigger_kind"],
        "title": r["title"],
        "model": r["model"],
        "status": r["status"],
        "rounds": r["rounds"],
        "cost_usd": _f(r["cost_usd"]),
        "answer": r["answer"],
        "error": r["error"],
        "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
    }
    if full:
        out["prompt"] = r["prompt"]
    return out


@router.get("/jarvis")
async def jarvis(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Everything the Jarvis page shows except the feed."""
    s, pool = c.st.settings, c.st.pool
    hb = await c.st.bus.health("jarvis")
    now = datetime.now(UTC)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tasks = await pool.fetch("SELECT * FROM jarvis_tasks ORDER BY id DESC LIMIT 15")
    today = await pool.fetchrow(
        "SELECT count(*) AS n, coalesce(sum(cost_usd), 0) AS usd,"
        " count(*) FILTER (WHERE origin = 'owner') AS asked FROM jarvis_tasks"
        " WHERE created_at >= $1",
        day,
    )
    acts = await pool.fetchval(
        "SELECT count(*) FROM jarvis_steps WHERE kind = 'act' AND ts >= $1", day
    )
    mem = await pool.fetch(
        "SELECT kind, count(*) AS n FROM jarvis_memory WHERE NOT retired GROUP BY kind"
    )
    latest = await pool.fetch(
        "SELECT id, kind, symbol, text, confidence, created_at, check_spec, samples, agree"
        " FROM jarvis_memory WHERE NOT retired"
        " ORDER BY (kind = 'rule') DESC, (check_spec IS NOT NULL) DESC, id DESC LIMIT 6"
    )
    books = {
        r["symbol"]: r
        for r in await pool.fetch(
            "SELECT b.symbol, b.mode, b.paused_until, b.pause_reason,"
            " (SELECT coalesce(sum(r_mult), 0) FROM bot_trades t WHERE t.strategy = 'autopilot'"
            "  AND t.symbol = b.symbol AND t.closed_at >= $1) AS today_r,"
            " (SELECT count(*) FROM bot_trades t WHERE t.strategy = 'autopilot'"
            "  AND t.symbol = b.symbol AND t.closed_at IS NULL) AS open"
            " FROM autopilot_books b",
            day,
        )
    }
    market = []
    for sym in T.SYMBOLS:
        m = await latest_mark(pool, sym, now)
        b = books.get(sym)
        market.append(
            {
                "symbol": sym,
                "price": _f(m.price) if m else None,
                "book": b["mode"] if b else None,
                "paused": bool(b and b["paused_until"] and b["paused_until"] > now),
                "today_r": _f(b["today_r"]) if b else None,
                "open": int(b["open"]) if b else 0,
            }
        )
    agents = [{"name": a, "up": bool(await c.st.bus.health(a))} for a in T.AGENTS]
    kill = await get_kill_state(pool)
    return {
        "on": bool(s.anthropic_api_key) and s.jarvis_enabled,
        "running": hb is not None,
        "now": {k: hb.get(k) for k in ("state", "task", "title", "tool", "round")} if hb else None,
        "budget": {"spent": _f(today["usd"]), "limit": s.jarvis_daily_usd},
        "today": {"thoughts": today["n"], "asked": today["asked"], "actions": acts},
        "models": {"fast": s.jarvis_model, "deep": s.jarvis_deep_model},
        "schedule": {
            "plan_utc": s.jarvis_plan_utc,
            "report_utc": s.jarvis_report_utc,
            "promote": {"confidence": learn.PROMOTE, "trades": learn.MIN_RULE},
        },
        "tasks": [_task(r) for r in tasks],
        "memory": {
            "counts": {r["kind"]: r["n"] for r in mem},
            "latest": [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "symbol": r["symbol"],
                    "text": r["text"],
                    "confidence": _f(r["confidence"]),
                    "created_at": r["created_at"].isoformat(),
                    "check": _check(r["check_spec"]),
                    "samples": int(r["samples"] or 0),
                    "agree": int(r["agree"] or 0),
                }
                for r in latest
            ],
        },
        "market": market,
        "agents": agents,
        "kill": kill.active,
        "tools": [{"name": t.name, "tier": t.tier, "about": t.description} for t in T.TOOLS],
        **(await _owner_lists(pool)),
        "desk": await _desk(pool),
        "book": await book.record(pool),  # its own paper book (stage 1: earn a record)
    }


async def _desk(pool: Any) -> dict[str, Any]:
    """The desk at a glance: each symbol's regime and its autopilot book's circuit breaker."""
    out = []
    for sym in T.SYMBOLS:
        rg = await desk.regime(pool, sym)
        cb = await desk.circuit(pool, strategy="autopilot", symbol=sym)
        out.append({"symbol": sym, "regime": rg.to_dict(), "circuit": cb.to_dict()})
    return {"symbols": out}


def _ts(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


async def _owner_lists(pool: Any) -> dict[str, Any]:
    """Proposals waiting for the owner (and the latest answered), changes they can undo, the
    build list."""
    await pool.execute(
        "UPDATE jarvis_proposals SET status = 'expired', decided_at = now()"
        " WHERE status = 'pending' AND expires_at < now()"
    )
    props = await pool.fetch(
        "(SELECT * FROM jarvis_proposals WHERE status = 'pending' ORDER BY id DESC)"
        " UNION ALL (SELECT * FROM jarvis_proposals WHERE status <> 'pending'"
        " ORDER BY id DESC LIMIT 5)"
    )
    chs = await pool.fetch("SELECT * FROM jarvis_changes ORDER BY ts DESC, id DESC LIMIT 10")
    ideas = await pool.fetch(
        "SELECT * FROM jarvis_ideas WHERE status = 'open' ORDER BY id DESC LIMIT 30"
    )
    return {
        "proposals": [_proposal(r) for r in props],
        "changes": [
            {
                "id": r["id"],
                "ts": _ts(r["ts"]),
                "task_id": r["task_id"],
                "tool": r["tool"],
                "symbol": r["symbol"],
                "summary": r["summary"],
                "undone_at": _ts(r["undone_at"]),
                "undone_by": r["undone_by"],
            }
            for r in chs
        ],
        "ideas": [_idea(r) for r in ideas],
    }


def _proposal(r: Any) -> dict[str, Any]:
    return {
        "id": r["id"], "ts": _ts(r["ts"]), "task_id": r["task_id"], "kind": r["kind"],
        "symbol": r["symbol"], "title": r["title"], "why": r["why"], "evidence": r["evidence"],
        "status": r["status"], "expires_at": _ts(r["expires_at"]), "decided_by": r["decided_by"],
        "result": r["result"],
    }  # fmt: skip


def _idea(r: Any) -> dict[str, Any]:
    return {"id": r["id"], "ts": _ts(r["ts"]), "task_id": r["task_id"], "title": r["title"],
            "why": r["why"], "evidence": r["evidence"], "status": r["status"]}  # fmt: skip


@router.get("/jarvis/steps")
async def steps(
    after: int = Query(0, ge=0),
    limit: int = Query(80, ge=1, le=300),
    task: int | None = Query(None, ge=1),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The live feed: steps newer than `after` (first call: the latest `limit`), oldest first."""
    if after:
        rows = await c.st.pool.fetch(
            "SELECT * FROM jarvis_steps WHERE id > $1 AND ($3::bigint IS NULL OR task_id = $3)"
            " ORDER BY id LIMIT $2",
            after,
            limit,
            task,
        )
    else:
        rows = await c.st.pool.fetch(
            "SELECT * FROM (SELECT * FROM jarvis_steps WHERE ($2::bigint IS NULL OR task_id = $2)"
            " ORDER BY id DESC LIMIT $1) x ORDER BY id",
            limit,
            task,
        )
    items = [_step(r) for r in rows]
    return {"items": items, "last": items[-1]["id"] if items else after}


@router.get("/jarvis/tasks/{tid}")
async def task(tid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    r = await c.st.pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
    if r is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No task {tid}"})
    rows = await c.st.pool.fetch("SELECT * FROM jarvis_steps WHERE task_id = $1 ORDER BY id", tid)
    return {**_task(r, full=True), "steps": [_step(x) for x in rows]}


@router.post("/jarvis/ask")
async def ask(body: AskBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Queue a question for Jarvis (deep model, goes before event thoughts)."""
    s = c.st.settings
    if not (s.anthropic_api_key and s.jarvis_enabled):
        raise HTTPException(
            503, {"error": "jarvis_off", "detail": "Jarvis is off: ANTHROPIC_API_KEY is not set."}
        )
    if await E.spent_today(c.st.pool) >= s.jarvis_daily_usd:
        raise HTTPException(
            429,
            {"error": "budget", "detail": f"Jarvis has used today's ${s.jarvis_daily_usd:g}."},
        )
    text = body.text.strip()
    tid = await E.create_task(
        c.st.pool,
        origin="owner",
        trigger_kind="ask",
        title=f"You asked: {text[:200]}",
        prompt=f"The owner asks:\n<question>\n{text}\n</question>",
        model=s.jarvis_deep_model,
        by=c.actor,
    )
    await c.audit("jarvis.ask", str(tid))
    return {"id": tid, "status": "queued"}


async def _open(c: Ctx, tid: int) -> None:
    st = await c.st.pool.fetchval("SELECT status FROM jarvis_tasks WHERE id = $1", tid)
    if st is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No task {tid}"})
    if st not in ("queued", "running"):
        raise HTTPException(409, {"error": "finished", "detail": f"Task {tid} is {st}"})


@router.post("/jarvis/tasks/{tid}/steer")
async def steer(tid: int, body: SteerBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    await _open(c, tid)
    await c.st.pool.execute(
        "UPDATE jarvis_tasks SET steer = concat_ws(' / ', steer, $2::text) WHERE id = $1",
        tid,
        body.text.strip(),
    )
    await c.audit("jarvis.steer", str(tid))
    return {"id": tid, "steered": True}


@router.post("/jarvis/tasks/{tid}/finish")
async def finish(tid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    await _open(c, tid)
    await c.st.pool.execute("UPDATE jarvis_tasks SET finish = true WHERE id = $1", tid)
    return {"id": tid, "finish": True}


@router.post("/jarvis/tasks/{tid}/cancel")
async def cancel(tid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    await _open(c, tid)
    await c.st.pool.execute(
        "UPDATE jarvis_tasks SET status = 'cancelled', finished_at = now() WHERE id = $1", tid
    )
    await E.step(c.st.pool, tid, "skip", "Cancelled by the owner")
    await c.audit("jarvis.cancel", str(tid))
    return {"id": tid, "status": "cancelled"}


# ------------------------------------------------------------------ the owner's side (phase 3)


@router.post("/jarvis/changes/{cid}/undo")
async def undo_change(cid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Put back what Jarvis changed (step-up if that adds risk to a live book)."""
    ch = await c.st.pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", cid)
    if ch is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No change {cid}"})
    more = await CH.adds_risk(c.st.pool, ch)
    if more:
        c.require_stepup(more)
    ok, text = await CH.undo(c.st.pool, cid, c.actor)
    if not ok:
        raise HTTPException(409, {"error": "not_undone", "detail": text})
    await E.step(c.st.pool, ch["task_id"], "act", f"You undid change #{cid}: {ch['summary']}",
                 {"change": cid, "by": c.actor})  # fmt: skip
    await c.audit("jarvis.undo", str(cid), summary=ch["summary"])
    return {"id": cid, "undone": True, "detail": text}


async def _pending(c: Ctx, pid: int) -> Any:
    r = await c.st.pool.fetchrow("SELECT * FROM jarvis_proposals WHERE id = $1", pid)
    if r is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No proposal {pid}"})
    if r["status"] == "pending" and r["expires_at"] < datetime.now(UTC):
        await c.st.pool.execute(
            "UPDATE jarvis_proposals SET status = 'expired', decided_at = now() WHERE id = $1", pid
        )
        raise HTTPException(409, {"error": "expired", "detail": "This proposal has expired."})
    if r["status"] != "pending":
        raise HTTPException(409, {"error": "decided", "detail": f"Already {r['status']}."})
    return r


async def _decide(c: Ctx, pid: int, status: str, result: str) -> None:
    await c.st.pool.execute(
        "UPDATE jarvis_proposals SET status = $2, decided_by = $3, decided_at = now(),"
        " result = $4 WHERE id = $1",
        pid, status, c.actor, result,
    )  # fmt: skip


@router.post("/jarvis/proposals/{pid}/approve")
async def approve(pid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Do what Jarvis proposed, through the autopilot's own route: the same readiness checks,
    step-up and audit as doing it by hand on Bot -> Autopilot."""
    from api.routes.autopilot import BookBody, set_book

    r = await _pending(c, pid)
    args = json.loads(r["args"]) if isinstance(r["args"], str) else dict(r["args"] or {})
    if r["kind"] == "go_live":
        body = BookBody(mode="live")
    elif r["kind"] == "live_risk":
        body = BookBody(**args)
        mode = await c.st.pool.fetchval(
            "SELECT mode FROM autopilot_books WHERE symbol = $1", r["symbol"]
        )
        if mode != "live":  # the book left live since: raising it now would be another thing
            await _decide(c, pid, "failed", f"{r['symbol']} is no longer live")
            raise HTTPException(409, {"error": "stale", "detail": f"{r['symbol']} is not live."})
    else:
        body = BookBody(resume=True)
    try:
        out = await set_book(r["symbol"], body, c)
    except HTTPException as e:
        if e.status_code == 403:  # step-up: the app asks for the code and sends this again
            raise
        detail = e.detail.get("detail") if isinstance(e.detail, dict) else str(e.detail)
        await _decide(c, pid, "failed", str(detail))
        raise
    await _decide(c, pid, "approved", json.dumps(out["changed"]))
    await E.step(c.st.pool, r["task_id"], "act", f"You approved: {r['title']}",
                 {"proposal": pid, "by": c.actor, "changed": out["changed"]})  # fmt: skip
    await c.audit("jarvis.approve", str(pid), title=r["title"])
    return {"id": pid, "status": "approved", "changed": out["changed"]}


@router.post("/jarvis/proposals/{pid}/reject")
async def reject(pid: int, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    r = await _pending(c, pid)
    await _decide(c, pid, "rejected", "rejected by the owner")
    await E.step(c.st.pool, r["task_id"], "act", f"You rejected: {r['title']}",
                 {"proposal": pid, "by": c.actor})  # fmt: skip
    await c.audit("jarvis.reject", str(pid), title=r["title"])
    return {"id": pid, "status": "rejected"}


class IdeaBody(BaseModel):
    status: Literal["open", "done", "dismissed"]


@router.get("/jarvis/ideas")
async def ideas(
    status: Literal["open", "done", "dismissed"] = "open",
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """The build list, also as Markdown to paste into a Claude Code session."""
    rows = await c.st.pool.fetch("SELECT * FROM jarvis_ideas WHERE status = $1 ORDER BY id", status)
    return {"items": [_idea(r) for r in rows], "markdown": IDEAS.markdown(rows)}


@router.post("/jarvis/ideas/{iid}")
async def set_idea(iid: int, body: IdeaBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    done = await c.st.pool.fetchval(
        "UPDATE jarvis_ideas SET status = $2, decided_by = $3, decided_at = now()"
        " WHERE id = $1 RETURNING id",
        iid, body.status, c.actor,
    )  # fmt: skip
    if done is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No idea {iid}"})
    await c.audit("jarvis.idea", str(iid), status=body.status)
    return {"id": iid, "status": body.status}
