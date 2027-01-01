"""Jarvis in the app (docs/JARVIS.md): what it is doing now, the live behind-the-scenes feed,
its tasks and memory, and the owner's controls (ask, steer, write it up now, cancel).

Nothing here places, changes or cancels an order. Asking queues a task for the jarvis agent
(audited); it counts against JARVIS_DAILY_USD like every other thought.

Jarvis's own book (docs/JARVIS.md §8): PUT /jarvis/book switches it off / paper / live. Going
LIVE needs a paper record that passes the readiness checks and step-up; raising its live caps
needs step-up; less risk (paper, off, lower caps) never does. Its "I'm ready" card (a
jarvis_live proposal) is approved through the same route. GET /jarvis/heads-up feeds the
app's spoken heads-ups about the owner's own positions and finished backtests.

The backtest lab (engine/jarvis/lab.py): POST /jarvis/backtests queues "backtest everything"
(the same as asking Jarvis); the jarvis agent runs it; GET /jarvis/backtests shows the result.
Read-only for the market: no orders, no strategy settings changed.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from api.deps import Ctx, ctx
from engine.analysis import evolve, paperquality
from engine.analysis.record import readiness
from engine.common import alertroute, claudecli, claudeusage
from engine.common.models import cost
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.state import latest_mark
from engine.jarvis import (
    book,
    brain,
    codeflow,
    desk,
    indic,
    lab,
    learn,
    quick,
    screen,
    triggers,
    watch,
)
from engine.jarvis import changes as CH
from engine.jarvis import engine as E
from engine.jarvis import ideas as IDEAS
from engine.jarvis import tools as T

log = logging.getLogger("api.jarvis")
router = APIRouter(tags=["jarvis"])


class ChartAt(BaseModel):
    """The chart a question is asked from (the chart's floating chat)."""

    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    res: str = Field(min_length=1, max_length=8, pattern=r"^[0-9]+[mhdwMHDW]?$")


CHART_RULE = (
    "\nThe owner asks from the {sym} chart ({res} candles) in the app: 'this chart', 'here',"
    " 'now', 'the price', 'buy or sell' are about {sym} unless they name another symbol. Read"
    " the chart with your tools before answering (chart_story first, then market, key_levels,"
    " smc, big_players, odds, regime; pre_trade_check for a trade they describe). When"
    " they ask whether to buy or sell, give a clear call: BUY, SELL or WAIT, with an entry, a"
    " stop-loss and a target (and the R:R), the reasons, and what would prove it wrong. It is a"
    " suggestion for the owner to decide on: you place nothing. Keep it short enough to read in"
    " a small chat window. When you make a call, start the answer with it: **BUY**, **SELL** or"
    " **WAIT**."
)


def res_minutes(res: str) -> int:
    """The chart's candle size in minutes, as the free chart reading takes it (1 min to 4h)."""
    n = int(re.sub(r"\D", "", res) or 15)
    return max(1, min(n * {"h": 60, "d": 1440, "w": 10080}.get(res[-1].lower(), 1), 240))


def chart_text(text: str, chart: ChartAt | None) -> str:
    """The question as the quick answers and the free brain read it: a question from the chart
    that names no symbol is about the chart's symbol."""
    if chart is None or quick.symbol_of(indic.to_english(text.lower())):
        return text
    return f"{text} {chart.symbol.upper()}"


class AskBody(BaseModel):
    text: str = Field(min_length=2, max_length=2000)
    # The language picked for the microphone. Jarvis answers in the language the question is
    # written in (indic.reply_lang): English text gets English even with Kannada picked.
    lang: Literal["en", "hi", "kn"] = "en"
    # spoken or typed: the free brain learns from both (engine/jarvis/brain.py)
    via: Literal["text", "voice"] = "text"
    # asked from the chart's chat window: the chart the owner is looking at
    chart: ChartAt | None = None
    # typed in the app's Ask window: Claude answers when it can, not the free rules
    chat: bool = False
    # Claude could not answer this one: the free reading instead
    free: bool = False


class DebateBody(BaseModel):
    """One trade for the bull vs bear debate (the chart's Debate button)."""

    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=3, max_length=20)
    side: Literal["buy", "sell"]
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    source: str = Field(default="chart idea", max_length=60)


class ScreenLogBody(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    command: str = Field(min_length=2, max_length=300)
    how: Literal["guess"] = "guess"


_screen: dict[str, Any] = {}


def _screen_client(s: Any) -> Any:
    """One shared client for the screen-command reader and translations: the Claude plan
    (claude -p) when it is on, else the API key (tests swap this function)."""
    key = (claudecli.cli_on(s), s.anthropic_api_key)
    if _screen.get("key") != key:
        _screen.update(key=key, client=claudecli.client(s, timeout=20.0))
    return _screen["client"]


LANG_RULE = {
    "hi": "Answer in simple spoken Hindi (Devanagari script), as one would say it aloud.",
    "kn": "Answer in simple spoken Kannada (Kannada script), as one would say it aloud.",
}
LANG_KEEP = (
    " Keep symbols (BTCUSD, XAUTUSD), prices, R values and times in digits as they are,"
    " and keep common trading words (stop, target, long, short) in English."
)


class LabBody(BaseModel):
    source: Literal["bybit", "delta"] = "bybit"
    days: int | None = Field(default=None, ge=7, le=1095)
    symbols: list[str] | None = Field(default=None, max_length=2)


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


@router.get("/jarvis/budget")
async def jarvis_budget(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Today's AI spend against the daily budget, for the pill on the chart's top line (the same
    numbers as the Jarvis screen's). On the Claude plan the spend is $0: `plan` has the plan's
    usage windows instead (engine/common/claudeusage.py) and the pill shows those."""
    out: dict[str, Any] = {
        "spent": round(await E.spent_today(c.st.pool), 4),
        "limit": c.st.settings.jarvis_daily_usd,
        "plan": None,
    }
    if claudecli.cli_on(c.st.settings):
        try:
            out["plan"] = await claudeusage.read(c.st.bus.redis)
        except Exception:  # Redis down: the pill shows the plan with no numbers
            out["plan"] = {"windows": [], "top": None, "seen_at": None, "today": None}
    return out


@router.get("/jarvis")
async def jarvis(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Everything the Jarvis page shows except the feed."""
    s, pool = c.st.settings, c.st.pool
    hb = await c.st.bus.health("jarvis")
    now = datetime.now(UTC)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # the newest 15, plus the owner's last 5 questions (event thoughts must not push a
    # question's answer off the page while it is still being read or worked on)
    tasks = await pool.fetch(
        "SELECT * FROM jarvis_tasks WHERE id IN ((SELECT id FROM jarvis_tasks ORDER BY id DESC"
        " LIMIT 15) UNION (SELECT id FROM jarvis_tasks WHERE origin = 'owner' ORDER BY id DESC"
        " LIMIT 5)) ORDER BY id DESC"
    )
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
    bots = {
        r["symbol"]: r
        for r in await pool.fetch(
            "SELECT symbol, coalesce(sum(r_mult) FILTER (WHERE closed_at >= $1), 0) AS today_r,"
            " count(*) FILTER (WHERE closed_at IS NULL) AS open FROM bot_trades"
            " WHERE closed_at IS NULL OR closed_at >= $1 GROUP BY symbol",
            day,
        )
    }
    market = []
    for sym in T.SYMBOLS:
        m = await latest_mark(pool, sym, now)
        b = bots.get(sym)
        market.append(
            {
                "symbol": sym,
                "price": _f(m.price) if m else None,
                "today_r": _f(b["today_r"]) if b else 0.0,
                "open": int(b["open"]) if b else 0,
            }
        )
    agents = [{"name": a, "up": bool(await c.st.bus.health(a))} for a in T.AGENTS]
    kill = await get_kill_state(pool)
    return {
        "on": claudecli.ai_on(s) and s.jarvis_enabled,
        "running": hb is not None,
        "now": {k: hb.get(k) for k in ("state", "task", "title", "tool", "round")} if hb else None,
        "budget": {"spent": _f(today["usd"]), "limit": s.jarvis_daily_usd},
        "today": {"thoughts": today["n"], "asked": today["asked"], "actions": acts},
        "models": {
            "fast": s.jarvis_model,
            "deep": s.jarvis_deep_model,
            "ask": s.jarvis_ask_model or s.jarvis_deep_model,
        },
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
        "book": await book.record(pool),  # its own book: paper record, live, the switch
        "env": str(getattr(s.delta_env, "value", s.delta_env)),
        "watching": [
            {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in p.items()}
            for p in await watch.owner_positions(pool)
        ],
    }


class JBookBody(BaseModel):
    mode: Literal["off", "paper", "live"] | None = None
    live_risk_usd: float | None = Field(default=None, gt=0, le=50)
    live_max_day: int | None = Field(default=None, ge=0, le=10)


@router.put("/jarvis/book")
async def set_jarvis_book(body: JBookBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Jarvis's own book: off / paper / live and its live caps (see the module notes)."""
    pool = c.st.pool
    cur = await book.state(pool)
    changes: dict[str, Any] = {}
    for k in ("mode", "live_risk_usd", "live_max_day"):
        v = getattr(body, k)
        if v is not None and v != cur[k]:
            changes[k] = v
    if not changes:
        return {"changed": {}}
    after = {**cur, **changes}
    riskier = []
    if after["mode"] == "live" and cur["mode"] != "live":
        ready = readiness(await book.paper_rs(pool))
        if not ready["ready"]:
            failed = "; ".join(x["text"] for x in ready["checks"] if not x["ok"])
            raise HTTPException(
                409, {"error": "not_ready", "detail": f"Jarvis is not ready for live: {failed}"}
            )
        riskier.append("turning Jarvis's book LIVE (real orders)")
    if after["mode"] == "live":
        for k, what in (("live_risk_usd", "risk a trade"), ("live_max_day", "trades a day")):
            if k in changes and changes[k] > cur[k]:
                riskier.append(f"raising Jarvis's live {what}")
    if riskier:
        c.require_stepup(" and ".join(riskier))
    await pool.execute(
        "UPDATE jarvis_book SET mode = $1, live_risk_usd = $2, live_max_day = $3,"
        " updated_by = $4, updated_at = now() WHERE id = 1",
        after["mode"], after["live_risk_usd"], after["live_max_day"], c.actor,
    )  # fmt: skip
    await c.audit("jarvis.book", "jarvis", changes=changes)
    if "mode" in changes:
        await E.step(pool, None, "act", f"The owner turned my book {changes['mode'].upper()}",
                     {"by": c.actor, "changes": changes})  # fmt: skip
    return {"changed": changes}


@router.get("/jarvis/heads-up")
async def heads_up(
    since: str | None = Query(None, max_length=40),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """What the app should say aloud since `since` (ISO time): Jarvis's checks of the owner's
    own positions and its "I'm ready" card. Without `since`: nothing, just the server time."""
    now = datetime.now(UTC)
    if not since:
        return {"now": now.isoformat(), "items": []}
    try:
        t0 = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError as e:
        raise HTTPException(422, {"error": "bad_since", "detail": "since: an ISO time"}) from e
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=UTC)
    rows = await c.st.pool.fetch(
        "SELECT id, title, answer, trigger_kind, finished_at FROM jarvis_tasks"
        " WHERE status = 'done' AND answer IS NOT NULL AND finished_at > $1"
        " AND (trigger_kind LIKE 'position\\_%' OR trigger_kind LIKE 'pos\\_%')"
        " ORDER BY finished_at LIMIT 5",
        t0,
    )
    items = [
        {"key": f"t{r['id']}", "ts": r["finished_at"].isoformat(), "title": r["title"],
         "text": r["answer"], "task": r["id"]}
        for r in rows
    ]  # fmt: skip
    for p in await c.st.pool.fetch(
        "SELECT id, ts, title, why FROM jarvis_proposals WHERE kind = 'jarvis_live'"
        " AND status = 'pending' AND ts > $1 ORDER BY ts LIMIT 1",
        t0,
    ):
        items.append({"key": f"p{p['id']}", "ts": p["ts"].isoformat(), "title": p["title"],
                      "text": p["why"], "proposal": p["id"]})  # fmt: skip
    for b in await c.st.pool.fetch(
        "SELECT id, status, finished_at, summary, error FROM jarvis_backtests"
        " WHERE status IN ('done', 'failed') AND finished_at > $1 ORDER BY finished_at LIMIT 2",
        t0,
    ):
        ok = b["status"] == "done"
        items.append({"key": f"b{b['id']}", "ts": b["finished_at"].isoformat(),
                      "title": f"Backtest #{b['id']} {'done' if ok else 'failed'}",
                      "text": b["summary"] if ok else f"Backtest {b['id']} failed: {b['error']}",
                      "backtest": b["id"]})  # fmt: skip
    items.sort(key=lambda x: x["ts"])
    return {"now": now.isoformat(), "items": items}


def _run(r: Any, full: bool) -> dict[str, Any]:
    d = {
        "id": r["id"], "status": r["status"], "source": r["source"], "days": r["days"],
        "symbols": list(r["symbols"]), "created_at": _ts(r["created_at"]),
        "created_by": r["created_by"], "finished_at": _ts(r["finished_at"]),
        "summary": r["summary"], "error": r["error"],
    }  # fmt: skip
    if full:
        d["rows"] = _detail(r["rows"]) or []
    return d


@router.get("/jarvis/backtests")
async def backtests(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The backtest lab: the latest run with every result, and the runs before it."""
    rows = await c.st.pool.fetch("SELECT * FROM jarvis_backtests ORDER BY id DESC LIMIT 6")
    return {
        "latest": _run(rows[0], True) if rows else None,
        "earlier": [_run(r, False) for r in rows[1:]],
        "sources": list(lab.SOURCES),
        "default_days": lab.DEFAULT_DAYS,
        "max_days": lab.MAX_DAYS,
    }


@router.post("/jarvis/backtests", status_code=202)
async def start_backtest(body: LabBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Backtest every strategy now (queued for the jarvis agent; one run at a time)."""
    try:
        rid, msg = await lab.queue(c.st.pool, c.actor, body.source, body.days, body.symbols)
    except lab.Busy as e:
        raise HTTPException(409, {"error": "busy", "detail": str(e)}) from None
    except ValueError as e:
        raise HTTPException(422, {"error": "cannot_run", "detail": str(e)}) from None
    await c.audit("jarvis.backtest", str(rid), source=body.source, days=body.days)
    return {"id": rid, "status": "queued", "message": msg}


async def _desk(pool: Any) -> dict[str, Any]:
    """The desk at a glance: each symbol's regime and the bots' circuit breaker."""
    out = []
    for sym in T.SYMBOLS:
        rg = await desk.regime(pool, sym)
        cb = await desk.circuit(pool, symbol=sym)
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
            "why": r["why"], "evidence": r["evidence"], "status": r["status"],
            "code_change_id": r.get("code_change_id")}  # fmt: skip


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


async def _in_lang(s: Any, pool: Any, text: str, lang: str) -> tuple[str, str, float]:
    """A data answer in the owner's language: one tiny call (English if that fails or there is
    no key). Returns (text, model, cost)."""
    if lang not in quick.LANG_NAME or not claudecli.ai_on(s):
        return text, "none", 0.0
    try:
        out, usage, model = await quick.translate(
            _screen_client(s), s.jarvis_screen_model, text, lang, pool
        )
    except Exception:
        log.warning("answer translation failed", exc_info=True)
        return text, "none", 0.0
    return out, model, cost(model, usage)


@router.post("/jarvis/ask")
async def ask(body: AskBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Queue a question for Jarvis (deep model, goes before event thoughts). A plain fact the
    app already has (a price, positions, P&L, ...) is answered at once from its data, without
    the AI and for nothing (engine/jarvis/quick.py), even with Jarvis off or over budget."""
    s = c.st.settings
    asked = body.text.strip()
    lang = indic.reply_lang(asked)
    seen = chart_text(asked, body.chart)  # what the free answers read (+ the chart's symbol)
    q = quick.match(seen)
    # why Claude can't take it, if it can't
    off = ""
    if body.free:
        off = "Claude could not answer"
    elif not (claudecli.ai_on(s) and s.jarvis_enabled):
        off = "Claude is off"
    elif await E.spent_today(c.st.pool) >= s.jarvis_daily_usd:
        off = "today's AI budget is used"
    # the Ask window: Claude answers (the owner has the plan for it), except a plain number
    chat = body.chat or body.chart is not None
    claude = chat and not off and not quick.plain_fact(q, asked)
    if claude:
        q = None
    if q is not None and q.kind == "unclear" and body.chart is not None:
        q = None  # a short question typed in the chart's chat is meant: the AI reads it
    if not claude and (q is None or q.kind == "unclear"):
        # the free brain: Time Machine, built-in rules, answers learned from the AI's
        hit = await brain.match(c.st.pool, seen)
        if hit is None and q is None and body.chart is not None and off:
            # no Claude: the chart's own reading (rules only) rather than no answer
            at = {"symbol": body.chart.symbol.upper(), "minutes": res_minutes(body.chart.res)}
            hit = brain.Hit("rule", [{"tool": "chart_story", "args": at}])
        if hit is not None:
            try:
                text = await brain.answer(
                    T.Ctx(pool=c.st.pool, bus=c.st.bus, actor=c.actor, settings=s), hit
                )
            except Exception:  # a free answer that fails goes on as before
                log.warning("free answer %s failed", hit.how, exc_info=True)
            else:
                text, model, spent = await _in_lang(s, c.st.pool, text, lang)
                tid = await brain.record(c.st.pool, text=asked, hit=hit, answer_text=text,
                                         by=c.actor, via=body.via, model=model,
                                         cost_usd=spent)  # fmt: skip
                await c.audit("jarvis.ask", str(tid), free=hit.how)
                out = {"id": tid, "status": "done", "free": hit.how}
                return {**out, "why_free": off} if chat and off else out
    if q is not None:
        try:
            text = await quick.answer(
                T.Ctx(pool=c.st.pool, bus=c.st.bus, actor=c.actor), q,
                daily_usd=s.jarvis_daily_usd, lang=lang,
            )  # fmt: skip
        except Exception:  # a quick answer that fails goes to the AI as before
            log.warning("quick answer %s failed", q.kind, exc_info=True)
        else:
            model, spent = "none", 0.0
            if q.kind not in quick.FIXED:
                text, model, spent = await _in_lang(s, c.st.pool, text, lang)
            tid = await quick.record(c.st.pool, text=asked, q=q, answer_text=text, by=c.actor,
                                     model=model, cost_usd=spent)  # fmt: skip
            await c.st.pool.execute("UPDATE jarvis_tasks SET via = $2 WHERE id = $1", tid, body.via)
            await c.audit("jarvis.ask", str(tid), quick=q.kind)
            return {"id": tid, "status": "done", "quick": q.kind}
    if not (claudecli.ai_on(s) and s.jarvis_enabled):
        raise HTTPException(
            503, {"error": "jarvis_off", "detail": "Jarvis is off: ANTHROPIC_API_KEY is not set."}
        )
    if await E.spent_today(c.st.pool) >= s.jarvis_daily_usd:
        raise HTTPException(
            429,
            {"error": "budget", "detail": f"Jarvis has used today's ${s.jarvis_daily_usd:g}."},
        )
    text = body.text.strip()
    # odd wording for a screen ("get the yellow metal up on the quarter-hour view"): one tiny
    # call to the small model; a command goes back to the browser to run, anything else on
    spent = 0.0
    # (a question typed in the chart's chat is about that chart, never a screen command)
    if (
        s.jarvis_screen_ai
        and body.chart is None
        and screen.looks_like_screen(indic.to_english(text))
    ):
        try:
            cmd, usage, used = await screen.read(
                _screen_client(s), s.jarvis_screen_model, text, c.st.pool
            )
            spent = cost(used, usage)
        except Exception:
            log.warning("screen reader failed", exc_info=True)
            cmd = None
        if cmd is not None:
            tid = await screen.record(
                c.st.pool, text=text, said=screen.describe(cmd), how="model", by=c.actor,
                model=used, cost_usd=spent,
            )  # fmt: skip
            await c.audit("jarvis.ask", str(tid), screen=cmd["kind"])
            return {"id": tid, "status": "done", "screen": cmd}
    tid = await E.create_task(
        c.st.pool,
        origin="owner",
        trigger_kind="ask",
        title=f"You asked: {text[:200]}",
        prompt=f"The owner asks:\n<question>\n{text}\n</question>"
        + (
            CHART_RULE.format(sym=body.chart.symbol.upper(), res=body.chart.res)
            if body.chart
            else ""
        )
        + (f"\n{LANG_RULE[lang]}{LANG_KEEP}" if lang in LANG_RULE else ""),
        model=s.jarvis_ask_model or s.jarvis_deep_model,
        by=c.actor,
    )
    await c.st.pool.execute("UPDATE jarvis_tasks SET via = $2 WHERE id = $1", tid, body.via)
    if spent:  # the screen reader's cents count in the day's budget
        await c.st.pool.execute(
            "UPDATE jarvis_tasks SET cost_usd = cost_usd + $2 WHERE id = $1", tid, spent
        )
    await c.audit("jarvis.ask", str(tid))
    return {"id": tid, "status": "queued"}


@router.post("/jarvis/debate")
async def debate(body: DebateBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Bull vs bear on one trade the owner is looking at, then a verdict (the debate playbook).
    Advice only: Jarvis places nothing; the owner still uses the order sheet."""
    s = c.st.settings
    buy = body.side == "buy"
    if (body.stop >= body.entry) if buy else (body.stop <= body.entry):
        raise HTTPException(
            422, {"error": "debate", "detail": "the stop must be on the losing side of the entry"}
        )
    if body.target is not None and (
        (body.target <= body.entry) if buy else (body.target >= body.entry)
    ):
        raise HTTPException(
            422,
            {"error": "debate", "detail": "the target must be on the winning side of the entry"},
        )
    if not (claudecli.ai_on(s) and s.jarvis_enabled):
        raise HTTPException(
            503, {"error": "jarvis_off", "detail": "Jarvis is off: ANTHROPIC_API_KEY is not set."}
        )
    if await E.spent_today(c.st.pool) >= s.jarvis_daily_usd:
        raise HTTPException(
            429,
            {"error": "budget", "detail": f"Jarvis has used today's ${s.jarvis_daily_usd:g}."},
        )
    sym = body.symbol.upper()
    side = "BUY" if buy else "SELL"
    tgt = f", target {body.target:g}" if body.target is not None else ""
    what = f"{side} {sym} at {body.entry:g}, stop {body.stop:g}{tgt} ({body.source.strip()})"
    tid = await E.create_task(
        c.st.pool,
        origin="owner",
        trigger_kind="ask",
        title=f"Debate: {what}"[:240],
        prompt=f"The owner is looking at this trade and has NOT placed it:\n<trade>\n{what}\n"
        f"</trade>\n{triggers.DEBATE_ASK} You cannot place or change orders; the owner decides.",
        model=s.jarvis_ask_model or s.jarvis_deep_model,
        by=c.actor,
    )
    # kept to grade the verdict against what the price did next (engine/jarvis/book.py); with no
    # target the plan is graded at 2R
    target = body.target if body.target is not None else body.entry + 2 * (body.entry - body.stop)
    try:
        await c.st.pool.execute(
            "INSERT INTO jarvis_debates (task_id, symbol, side, entry, stop, target, source)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7)",
            tid, sym, body.side, body.entry, body.stop, target, body.source.strip(),
        )  # fmt: skip
    except Exception:  # the debate itself is queued: only its grading is lost
        log.exception("debate %s not kept for grading", tid)
    await c.audit("jarvis.debate", str(tid), symbol=sym, side=body.side)
    return {"id": tid, "status": "queued"}


@router.post("/jarvis/screen-log")
async def screen_log(body: ScreenLogBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The owner said yes to "Did you mean …?": keep the wording for the free reader."""
    tid = await screen.record(
        c.st.pool, text=body.text.strip(), said=body.command.strip(), how=body.how, by=c.actor
    )
    return {"id": tid}


@router.get("/jarvis/screen-log")
async def screen_log_list(
    c: Ctx = Depends(ctx),  # noqa: B008
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """Wordings the free reader missed (guessed and confirmed, or read by the small model)."""
    return {"items": await screen.recent(c.st.pool, limit)}


class LearnedBody(BaseModel):
    enabled: bool


@router.get("/jarvis/learned")
async def learned(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The free brain: answers learned from the AI's, and how many questions went free."""
    last = await c.st.bus.redis.get(f"{c.st.bus.prefix}jarvis:trained")
    return {
        "items": await brain.learned_list(c.st.pool),
        "stats": await brain.stats(c.st.pool),
        "trained_at": last.decode() if isinstance(last, bytes) else last,
    }


@router.put("/jarvis/learned/{lid}")
async def learned_switch(lid: int, body: LearnedBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Switch a learned answer off (that wording goes to the AI again) or back on."""
    r = await c.st.pool.fetchval(
        "UPDATE jarvis_learned SET enabled = $2 WHERE id = $1 RETURNING id", lid, body.enabled
    )
    if r is None:
        raise HTTPException(404, {"error": "not_found", "detail": f"No learned answer {lid}"})
    await c.audit("jarvis.learned", str(lid), enabled=body.enabled)
    return {"id": lid, "enabled": body.enabled}


@router.post("/jarvis/learned/train")
async def learned_train(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Train now (it also runs every night): code only, no AI, $0."""
    t = await brain.train(c.st.pool)
    await c.st.bus.redis.set(f"{c.st.bus.prefix}jarvis:trained", datetime.now(UTC).isoformat())
    await E.step(c.st.pool, None, "learn", t.line(), {"learned": t.learned})
    return {"asked": t.asked, "usable": t.usable, "learned": t.learned, "refreshed": t.refreshed,
            "text": t.line()}  # fmt: skip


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
    """Do what Jarvis proposed, through the same route as doing it by hand: the same checks,
    step-up and audit."""
    r = await _pending(c, pid)
    args = json.loads(r["args"]) if isinstance(r["args"], str) else dict(r["args"] or {})
    if r["kind"] == "jarvis_live":  # "I'm ready": the same checks as the switch on the screen
        try:
            out = await set_jarvis_book(JBookBody(mode="live"), c)
        except HTTPException as e:
            if e.status_code == 403:
                raise
            detail = e.detail.get("detail") if isinstance(e.detail, dict) else str(e.detail)
            await _decide(c, pid, "failed", str(detail))
            raise
        await _decide(c, pid, "approved", json.dumps(out["changed"]))
        await c.audit("jarvis.approve", str(pid), title=r["title"])
        return {"id": pid, "status": "approved", "changed": out["changed"]}
    if r["kind"] in ("risk_limits", "plan_off"):  # the owner's own guards: their own routes
        return await _approve_mine(c, pid, r, args)
    if r["kind"] in ("strategy_params", "alert_trust"):  # the weekly tune-up's cards
        return await _approve_tuneup(c, pid, r, args)
    if r["kind"] == "self_improve":  # paper only: no code needed
        await evolve.switch(c.st.pool, True, c.actor)
        await _decide(c, pid, "approved", json.dumps(args))
        await c.audit("jarvis.approve", str(pid), title=r["title"])
        return {"id": pid, "status": "approved", "changed": args}
    if r["kind"] == "all_alerts":  # what is sent to the phone; no trade changes
        await alertroute.switch(c.st.pool, False, c.actor)
        await _decide(c, pid, "approved", json.dumps(args))
        await c.audit("jarvis.approve", str(pid), title=r["title"])
        return {"id": pid, "status": "approved", "changed": args}
    if r["kind"] == "paper_all":  # paper only
        await paperquality.switch(c.st.pool, False, c.actor)
        await _decide(c, pid, "approved", json.dumps(args))
        await c.audit("jarvis.approve", str(pid), title=r["title"])
        return {"id": pid, "status": "approved", "changed": args}
    await _decide(c, pid, "failed", "the autopilot was removed")
    raise HTTPException(409, {"error": "stale", "detail": "This card is about the autopilot,"
                              " which was removed."})  # fmt: skip


async def _approve_mine(c: Ctx, pid: int, r: Any, args: dict[str, Any]) -> dict[str, Any]:
    """risk_limits through PUT /risk-limits (step-up when it loosens, the same checks as the
    Risk page); plan_off through PUT /positions/{symbol}/plan (as the switch on Positions)."""
    from api.routes.trading import PlanBody, position_plan, put_limits

    try:
        if r["kind"] == "risk_limits":
            await put_limits(args, "*", c)
        else:
            await position_plan(r["symbol"], PlanBody(**args), c)
    except HTTPException as e:
        if e.status_code == 403:  # step-up: the app asks for the code and sends this again
            raise
        detail = e.detail.get("detail") if isinstance(e.detail, dict) else str(e.detail)
        await _decide(c, pid, "failed", str(detail))
        raise
    await _decide(c, pid, "approved", json.dumps(args))
    await E.step(c.st.pool, r["task_id"], "act", f"You approved: {r['title']}",
                 {"proposal": pid, "by": c.actor, "changed": args})  # fmt: skip
    await c.audit("jarvis.approve", str(pid), title=r["title"])
    return {"id": pid, "status": "approved", "changed": args}


async def _approve_tuneup(c: Ctx, pid: int, r: Any, args: dict[str, Any]) -> dict[str, Any]:
    """strategy_params through PUT /strategies/{name}/params (validated, step-up when the strategy
    trades, audited: the same as the Strategies page); alert_trust: the kind's calls back."""
    from api.routes.trading import StrategyParamsBody, put_strategy_params
    from engine.common import jsonx

    try:
        if r["kind"] == "strategy_params":
            raw = await c.st.pool.fetchval("SELECT params FROM strategies WHERE name = $1",
                                           r["symbol"])  # fmt: skip
            saved = jsonx.loads(raw) if isinstance(raw, str | bytes) else dict(raw or {})
            await put_strategy_params(r["symbol"], StrategyParamsBody(params={**saved, **args}), c)
        else:
            await c.st.pool.execute(
                "UPDATE alert_trust SET trusted = true, why = $2, updated_at = now(),"
                " updated_by = $3 WHERE source = $1",
                r["symbol"], f"trusted again: {r['why']}", c.actor,
            )  # fmt: skip
    except HTTPException as e:
        if e.status_code == 403:  # step-up: the app asks for the code and sends this again
            raise
        detail = e.detail.get("detail") if isinstance(e.detail, dict) else str(e.detail)
        await _decide(c, pid, "failed", str(detail))
        raise
    await _decide(c, pid, "approved", json.dumps(args))
    await c.audit("jarvis.approve", str(pid), title=r["title"])
    return {"id": pid, "status": "approved", "changed": args}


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


class IdeasToClaude(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=10)


@router.post("/jarvis/ideas/send", status_code=201)
async def ideas_to_claude(body: IdeasToClaude, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """The picked build-list ideas as one code change for Claude, drafted (the owner sends it
    from the Code tab with a fresh code, as any change)."""
    cid, msg = await codeflow.from_ideas(c.st.pool, c.actor, body.ids)
    if cid is None:
        raise HTTPException(422, {"error": "refused", "detail": msg})
    await c.audit("jarvis.ideas.draft", str(cid), ideas=body.ids)
    return {"id": cid, "status": "proposed", "detail": msg}


@router.get("/jarvis/ideas")
async def ideas(
    status: Literal["open", "done", "dismissed", "sent"] = "open",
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
    if body.status == "open":  # brought back: no longer part of a change
        await c.st.pool.execute("UPDATE jarvis_ideas SET code_change_id = NULL WHERE id = $1", iid)
    await c.audit("jarvis.idea", str(iid), status=body.status)
    return {"id": iid, "status": body.status}
