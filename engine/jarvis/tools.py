"""Jarvis's tools: thin wrappers over what the platform already has, each with a risk tier.

Tiers (docs/JARVIS.md §3):
  read  - look only;
  safe  - takes risk away or only writes Jarvis's own notes (pause a book, kill switch, remember).
There is no tier that adds risk: no tool can place or change an order, go live, raise risk or
read a secret. A tool returns a short text (the model reads it) and never raises: an error
becomes a sentence. Results are cut to MAX_CHARS.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.common.bus import RedisBus
from engine.common.trading.streams import ALERTS, CONTROL

log = logging.getLogger("jarvis.tools")
MAX_CHARS = 4000
SYMBOLS = ("BTCUSD", "XAUTUSD")
AGENTS = (
    "market_data", "risk", "execution", "reconciliation", "strategy_runner", "alerts",
    "setups", "news", "autopilot", "reviewer",
)  # fmt: skip


@dataclass
class Ctx:
    pool: Any
    bus: RedisBus | None
    task_id: int | None = None
    actor: str = "jarvis"


Fn = Callable[[Ctx, dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class Tool:
    name: str
    tier: str  # read | safe
    description: str
    schema: dict[str, Any]
    fn: Fn

    def spec(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.schema}


def _obj(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props or {},
        "required": required or [],
        "additionalProperties": False,
    }


SYM = {"type": "string", "enum": list(SYMBOLS), "description": "BTCUSD (bitcoin) or XAUTUSD (gold)"}


def _check_schema() -> dict[str, Any]:
    from engine.jarvis.learn import CHECK_SCHEMA

    return CHECK_SCHEMA


CHECK = _check_schema()


def _sym(args: dict[str, Any]) -> str:
    s = str(args.get("symbol") or "BTCUSD").upper()
    if s not in SYMBOLS:
        raise ValueError(f"unknown symbol {s}; use BTCUSD or XAUTUSD")
    return s


def _n(v: Any, nd: int = 2) -> str:
    return "-" if v is None else f"{float(v):,.{nd}f}"


# ------------------------------------------------------------------ read


async def market(c: Ctx, a: dict[str, Any]) -> str:
    from engine.analysis import ai

    return await ai.build_context(c.pool, _sym(a))


async def positions(c: Ctx, a: dict[str, Any]) -> str:
    rows = await c.pool.fetch(
        "SELECT symbol, size, entry_price FROM positions WHERE size <> 0 ORDER BY symbol"
    )
    out = ["Live positions on Delta (testnet or production, as the server is set):"]
    out += [f"- {r['symbol']} size {r['size']} entry {_n(r['entry_price'], 1)}" for r in rows]
    if not rows:
        out.append("- none")
    bots = await c.pool.fetch(
        "SELECT mode, strategy, symbol, side, entry, stop_loss, take_profit, opened_at"
        " FROM bot_trades WHERE closed_at IS NULL ORDER BY opened_at DESC LIMIT 20"
    )
    out.append("Open bot / autopilot trades:")
    out += [
        f"- {r['mode'].upper()} {r['strategy']} {r['symbol']} {r['side']} @ {_n(r['entry'], 1)}"
        f" SL {_n(r['stop_loss'], 1)} TP {_n(r['take_profit'], 1)}"
        f" since {r['opened_at']:%d %b %H:%M}"
        for r in bots
    ] or ["- none"]
    return "\n".join(out)


async def trades(c: Ctx, a: dict[str, Any]) -> str:
    days = max(1, min(int(a.get("days") or 3), 30))
    sym = a.get("symbol")
    rows = await c.pool.fetch(
        "SELECT mode, strategy, symbol, side, result, r_mult, pnl_usd, exit_reason, lesson,"
        " closed_at FROM bot_trades WHERE closed_at >= $1 AND ($2::text IS NULL OR symbol = $2)"
        " AND result IS DISTINCT FROM 'refused' ORDER BY closed_at DESC LIMIT 25",
        datetime.now(UTC) - timedelta(days=days),
        _sym(a) if sym else None,
    )
    if not rows:
        return f"No closed bot / autopilot trades in the last {days} days."
    rs = [float(r["r_mult"]) for r in rows if r["r_mult"] is not None]
    head = (
        f"{len(rows)} closed trades in {days} days; {sum(1 for x in rs if x > 0)} won;"
        f" total {sum(rs):+.2f}R."
    )
    lines = [
        f"- {r['closed_at']:%d %b %H:%M} {r['mode']} {r['strategy']} {r['symbol']} {r['side']}"
        f" {r['result'] or ''} {_n(r['r_mult'])}R ${_n(r['pnl_usd'])}"
        + (f" exit {r['exit_reason']}" if r["exit_reason"] else "")
        + (f" lesson: {r['lesson']}" if r["lesson"] else "")
        for r in rows
    ]
    return "\n".join([head, *lines])


async def autopilot(c: Ctx, a: dict[str, Any]) -> str:
    books = await c.pool.fetch("SELECT * FROM autopilot_books ORDER BY symbol")
    out = ["Autopilot books:"]
    for b in books:
        paused = (
            f" PAUSED until {b['paused_until']:%d %b %H:%M} ({b['pause_reason']})"
            if b["paused_until"] and b["paused_until"] > datetime.now(UTC)
            else ""
        )
        out.append(
            f"- {b['symbol']}: {b['mode']} risk ${_n(b['risk_usd'])} max {b['max_trades_day']}/day"
            f" daily loss {b['daily_loss_r']}R{paused}"
        )
    plays = await c.pool.fetch(
        "SELECT symbol, setup, state, trades, avg_r, hist_trades, hist_avg_r"
        " FROM autopilot_playbook"
        " ORDER BY symbol, setup"
    )
    out.append("Playbook (paper results; 90-day replay):")
    out += [
        f"- {p['symbol']} {p['setup']}: {p['state']} {p['trades']} trades {_n(p['avg_r'])}R/trade;"
        f" replay {p['hist_trades'] if p['hist_trades'] is not None else '-'} trades"
        f" {_n(p['hist_avg_r'])}R"
        for p in plays
    ] or ["- empty"]
    return "\n".join(out)


async def key_levels(c: Ctx, a: dict[str, Any]) -> str:
    from engine.autopilot import levels

    sym = _sym(a)
    lv = await levels.load(c.pool, sym)
    strong = [x for x in lv if x.strong]
    if not lv:
        return f"No key levels for {sym} yet (built by the nightly autopilot review)."
    lines = [f"{sym}: {len(strong)} strong of {len(lv)} levels (from 60 days of 1h swings)."]
    lines += [f"- {levels.level_text(x)}" for x in sorted(strong, key=lambda x: x.price)]
    return "\n".join(lines)


async def journal(c: Ctx, a: dict[str, Any]) -> str:
    from engine.analysis import marketjournal as mj

    sym = _sym(a)
    sc = await mj.scorecard(c.pool, sym)
    last = await c.pool.fetch(
        "SELECT created_at, bias, confidence, headline, outcome FROM market_checkins"
        " WHERE symbol = $1 ORDER BY created_at DESC LIMIT 4",
        sym,
    )
    lines = [mj.scorecard_text(sc, sym), "Latest calls:"]
    lines += [
        f"- {r['created_at']:%H:%M} {r['bias']} ({r['confidence']}) {r['headline']}"
        f" -> {r['outcome'] or 'open'}"
        for r in last
    ] or ["- none"]
    return "\n".join(lines)


async def reviews(c: Ctx, a: dict[str, Any]) -> str:
    rows = await c.pool.fetch(
        "SELECT created_at, symbol, mode, strategy, phase, grade, verdict, improve"
        " FROM trade_reviews WHERE phase IN ('open', 'close') ORDER BY created_at DESC LIMIT 8"
    )
    if not rows:
        return "No AI trade reviews yet."
    return "\n".join(
        f"- {r['created_at']:%d %b %H:%M} {r['symbol']} {r['mode']} {r['strategy']} {r['phase']}"
        f" grade {r['grade']}: {r['verdict']} Improve: {r['improve']}"
        for r in rows
    )


async def health(c: Ctx, a: dict[str, Any]) -> str:
    from engine.common.trading.killswitch import get_kill_state

    k = await get_kill_state(c.pool)
    out = [f"Kill switch: {'ON (' + str(k.reason) + ')' if k.active else 'off'}"]
    if c.bus is not None:
        for name in AGENTS:
            h = await c.bus.health(name)
            out.append(f"- {name}: {'running' if h else 'NOT REPORTING'}")
    return "\n".join(out)


async def recall(c: Ctx, a: dict[str, Any]) -> str:
    q = str(a.get("query") or "").strip()
    rows = await c.pool.fetch(
        "SELECT id, kind, symbol, text, confidence FROM jarvis_memory WHERE NOT retired"
        " AND ($1 = '' OR text ILIKE '%' || $1 || '%' OR symbol = upper($1))"
        " ORDER BY confidence DESC, id DESC LIMIT 15",
        q,
    )
    if not rows:
        return "Nothing remembered about that yet."
    await c.pool.execute(
        "UPDATE jarvis_memory SET uses = uses + 1 WHERE id = ANY($1::bigint[])",
        [r["id"] for r in rows],
    )
    return "\n".join(
        f"- #{r['id']} {r['kind']}{' ' + r['symbol'] if r['symbol'] else ''}"
        f" (confidence {float(r['confidence']):.2f}): {r['text']}"
        for r in rows
    )


# ------------------------------------------------------------------ safe


async def news(c: Ctx, a: dict[str, Any]) -> str:
    hours = max(1, min(int(a.get("hours") or 12), 72))
    now = datetime.now(UTC)
    items = await c.pool.fetch(
        "SELECT published_at, source, topic, level, title FROM news_items"
        " WHERE published_at >= $1 ORDER BY (level = 'major') DESC, published_at DESC LIMIT 10",
        now - timedelta(hours=hours),
    )
    ev = await c.pool.fetch(
        "SELECT at, country, impact, title, forecast, previous FROM econ_events"
        " WHERE at BETWEEN $1 AND $2"
        " ORDER BY at LIMIT 10",
        now - timedelta(hours=1),
        now + timedelta(hours=24),
    )
    out = [f"News, last {hours} h:"]
    out += [
        f"- {r['published_at']:%d %b %H:%M} {r['level']} {r['topic']} ({r['source']}): {r['title']}"
        for r in items
    ] or ["- none"]
    out.append("Economic calendar, next 24 h (UTC):")
    out += [
        f"- {r['at']:%d %b %H:%M} {r['country']} {r['impact']}: {r['title']}"
        + (f" (forecast {r['forecast']}, previous {r['previous']})" if r["forecast"] else "")
        for r in ev
    ] or ["- nothing important"]
    return "\n".join(out)


async def my_day(c: Ctx, a: dict[str, Any]) -> str:
    since = datetime.now(UTC) - timedelta(hours=24)
    tasks = await c.pool.fetch(
        "SELECT id, origin, title, status, cost_usd FROM jarvis_tasks WHERE created_at >= $1"
        " AND ($2::bigint IS NULL OR id <> $2) ORDER BY id",
        since,
        c.task_id,
    )
    acts = await c.pool.fetch(
        "SELECT ts, title FROM jarvis_steps WHERE kind = 'act' AND ts >= $1 ORDER BY id", since
    )
    learned = await c.pool.fetch(
        "SELECT id, kind, text FROM jarvis_memory WHERE created_at >= $1 ORDER BY id", since
    )
    usd = sum(float(t["cost_usd"]) for t in tasks)
    out = [f"Your last 24 h: {len(tasks)} thoughts, ${usd:.2f}."]
    out += [f"- #{t['id']} {t['origin']} {t['status']}: {t['title']}" for t in tasks]
    out.append("Actions:")
    out += [f"- {r['ts']:%H:%M} {r['title']}" for r in acts] or ["- none"]
    out.append("Saved to memory:")
    out += [f"- #{r['id']} {r['kind']}: {r['text']}" for r in learned] or ["- nothing"]
    return "\n".join(out)


async def remember(c: Ctx, a: dict[str, Any]) -> str:
    kind = str(a.get("kind") or "note")
    if kind not in ("pattern", "mistake", "note"):
        kind = "note"
    text = str(a.get("text") or "").strip()[:500]
    if not text:
        return "Nothing to remember: the text was empty."
    sym = _sym(a) if a.get("symbol") else None
    from engine.jarvis import learn

    spec = learn.clean(a.get("check")) if kind == "pattern" else None
    if spec is not None and sym and "symbol" not in spec:
        spec["symbol"] = sym
    dup = await c.pool.fetchval(
        "SELECT id FROM jarvis_memory WHERE NOT retired AND lower(text) = lower($1)", text
    )
    if dup is not None:
        return f"Already remembered as #{dup}."
    mid = await c.pool.fetchval(
        "INSERT INTO jarvis_memory (kind, symbol, text, evidence, task_id, check_spec) VALUES"
        " ($1, $2, $3, $4, $5, $6::jsonb) RETURNING id",
        kind,
        sym,
        text,
        str(a.get("evidence") or "")[:1000] or None,
        c.task_id,
        json.dumps(spec) if spec else None,
    )
    if spec:
        return (
            f"Remembered as #{mid} (pattern, confidence 0.50). Checked every night on new trades:"
            f" {learn.describe(spec)}."
        )
    hint = " Add a `check` so the code can test it." if kind == "pattern" else ""
    return f"Remembered as #{mid} ({kind}).{hint}"


async def pause_autopilot(c: Ctx, a: dict[str, Any]) -> str:
    sym = _sym(a)
    hours = max(1.0, min(float(a.get("hours") or 4), 24.0))
    reason = str(a.get("reason") or "paused by Jarvis")[:200]
    until = datetime.now(UTC) + timedelta(hours=hours)
    row = await c.pool.fetchrow(
        "UPDATE autopilot_books SET paused_until = greatest(coalesce(paused_until, $2), $2),"
        " pause_reason = $3, updated_by = $4, updated_at = now() WHERE symbol = $1"
        " RETURNING paused_until",
        sym,
        until,
        f"Jarvis: {reason}",
        c.actor,
    )
    if row is None:
        return f"No autopilot book for {sym}."
    if c.bus is not None:
        await c.bus.publish_json(
            ALERTS,
            "jarvis.act",
            {
                "severity": "important",
                "agent": f"jarvis:pause:{sym}:{c.task_id}",
                "title": f"JARVIS paused the {sym} autopilot for {hours:g} h: {reason}",
                "note": "No new trades until then; open trades keep their stops. Undo:"
                " Bot -> Autopilot.",
            },
        )
    return f"Paused {sym} autopilot until {row['paused_until']:%d %b %H:%M} UTC (no new trades)."


async def kill_switch(c: Ctx, a: dict[str, Any]) -> str:
    from engine.common.trading.killswitch import set_kill_state

    reason = str(a.get("reason") or "").strip()[:300]
    if len(reason) < 10:
        return "Refused: say clearly why (at least a sentence) before stopping all trading."
    await set_kill_state(c.pool, True, actor=c.actor, reason=f"Jarvis: {reason}")
    if c.bus is not None:
        await c.bus.publish_json(CONTROL, "kill", {"reason": reason, "by": c.actor})
        await c.bus.publish_json(
            ALERTS,
            "jarvis.act",
            {
                "severity": "critical",
                "agent": f"jarvis:kill:{c.task_id}",
                "title": f"JARVIS turned the KILL SWITCH ON: {reason}",
                "note": "All new orders are blocked. Releasing it needs you and your code.",
            },
        )
    return "Kill switch is ON: new orders are blocked. Only the owner can release it."


TOOLS: tuple[Tool, ...] = (
    Tool("market", "read", "Price, % changes, ranges, 4h trend, value area and recent setups for"
         " one symbol: the analyst's market snapshot.", _obj({"symbol": SYM}, ["symbol"]), market),
    Tool("positions", "read", "Live Delta positions and open bot / autopilot trades (paper and"
         " live).", _obj(), positions),
    Tool("trades", "read", "Closed bot / autopilot trades with R, exit reason and lesson.",
         _obj({"symbol": SYM, "days": {"type": "integer", "minimum": 1, "maximum": 30}}), trades),
    Tool("autopilot", "read", "Autopilot books (mode, risk, pause) and the playbook per setup with"
         " paper results and the 90-day replay.", _obj(), autopilot),
    Tool("key_levels", "read", "Strong support / resistance learned from 60 days of prices.",
         _obj({"symbol": SYM}, ["symbol"]), key_levels),
    Tool("journal", "read", "The market journal: the analyst's 15-minute calls and how often they"
         " were right.", _obj({"symbol": SYM}, ["symbol"]), journal),
    Tool("reviews", "read", "The latest AI reviews of trades (grade, verdict, what to improve).",
         _obj(), reviews),
    Tool("health", "read", "Kill switch state and which platform agents are running.", _obj(),
         health),
    Tool("news", "read", "Recent market news and the economic calendar for the next 24 h.",
         _obj({"hours": {"type": "integer", "minimum": 1, "maximum": 72}}), news),
    Tool("my_day", "read", "Your own last 24 h: your thoughts, actions and what you saved.",
         _obj(), my_day),
    Tool("recall", "read", "Search what you remembered before (patterns, mistakes, notes).",
         _obj({"query": {"type": "string"}}), recall),
    Tool("remember", "safe", "Save something you learned so later thoughts can use it: a pattern"
         " (with how to check it), a mistake you made, or a note. Only facts, not greetings.",
         _obj({"kind": {"type": "string", "enum": ["pattern", "mistake", "note"]},
               "text": {"type": "string"}, "evidence": {"type": "string"}, "symbol": SYM,
               "check": CHECK},
              ["kind", "text"]), remember),
    Tool("pause_autopilot", "safe", "Pause one autopilot book (no new trades) for 1-24 hours."
         " Takes risk away only; open trades keep their stops. Use on a bad streak or a"
         " dangerous market.", _obj({"symbol": SYM, "hours": {"type": "number", "minimum": 1,
         "maximum": 24}, "reason": {"type": "string"}}, ["symbol", "reason"]), pause_autopilot),
    Tool("kill_switch", "safe", "Emergency: block ALL new orders (kill switch on). Only for a real"
         " danger (runaway losses, an agent misbehaving, orders failing). The owner releases it.",
         _obj({"reason": {"type": "string"}}, ["reason"]), kill_switch),
)  # fmt: skip
BY_NAME = {t.name: t for t in TOOLS}
TIERS = ("read", "safe")  # the only tiers a tool may have


async def run_tool(c: Ctx, name: str, args: dict[str, Any]) -> tuple[str, str, bool]:
    """(tier, result text, ok). Unknown tools and errors come back as text, never raise."""
    t = BY_NAME.get(name)
    if t is None:
        return "none", f"No tool called {name}.", False
    if t.tier not in TIERS:  # defence in depth: nothing outside the table ever runs
        return t.tier, f"Refused: {name} is not allowed.", False
    try:
        out = await t.fn(c, args or {})
        return t.tier, out[:MAX_CHARS], True
    except Exception as e:
        log.warning("tool %s failed: %s", name, e)
        return t.tier, f"The tool {name} failed: {str(e)[:300]}", False
