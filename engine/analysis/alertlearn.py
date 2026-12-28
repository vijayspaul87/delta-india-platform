"""What the alerts learned from their own results: once a day, rules only, no AI needed.

Every alert's idea is graded on candles (engine/analysis/verdict.py). Per alert kind and symbol
this counts the calls that were right, that failed, the WAITs that missed a winner and the WAITs
that saved a loss, and what following the calls made per trade after fees, one trade at a time
(alerts overlap: ten on one move are not ten proofs). Then:

- a kind that loses on a symbol is doubted there at once: its calls say WAIT, and a STRONG alert
  of a doubted kind is graded but not sent. Undo: the Jarvis screen.
- a doubted kind whose ideas earned since is proposed for trust again (a card; the owner decides).
- a lesson from Claude's nightly research (research.py) that held on past calls is tested again on
  the calls AFTER it was found. Only when those lost too do matching calls say WAIT; otherwise it is
  dropped. On past prices, choosing by past results alone did not find better ideas
  (docs/strategies/strong_4h.md), so nothing here makes an alert stronger: learning only holds back.

The owner's undo is respected: after it only newer calls count.
"""

from __future__ import annotations

import json
import logging
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import verdict
from engine.analysis.conviction import H1_HOLD
from engine.analysis.research import FILTER_KEYS, Rec, matches

log = logging.getLogger(__name__)

AT_UTC = 20  # 01:30 IST, before the weekly tune-up and the paper tuner
DAYS = 90
MIN_N = 20  # trades, one at a time, before a kind is judged
LOSING_T = -1.28  # about 90% sure it is not bad luck: enough to wait, which risks nothing
EARN_R, EARN_T = 0.10, 1.28
TRUST_N = 10
LESSON_N = 15  # later calls a lesson would have stopped, before it is judged
LESSON_MAX_N = 40  # not clearly losing after this many: dropped
LESSON_DAYS = 60
LESSON_SHARE = 0.5  # a lesson that stops more of the calls than this is no lesson
STRONG = "signal.strong"
WORDS = {"early": f"too early (under {MIN_N})", "losing": "losing: its calls say WAIT",
         "unclear": "no clear result", "earning": "earning, not proven"}  # fmt: skip


def key(kind: str, symbol: str) -> str:
    """alert_trust.source of one kind on one symbol (the bare kind = on every symbol)."""
    return f"{kind}:{symbol}"


def one_at_a_time(rows: Iterable[Any]) -> list[Any]:
    """The calls you could really have held: per kind and symbol, none while one is running."""
    busy: dict[tuple[str, str], datetime] = {}
    out = []
    for r in sorted(rows, key=lambda x: x["created_at"]):
        k = (r["source"], r["symbol"])
        if k in busy and r["created_at"] < busy[k]:
            continue
        busy[k] = r["graded_at"] or r["created_at"]
        out.append(r)
    return out


def t_of(rs: list[float]) -> float:
    if len(rs) < 2:
        return 0.0
    s = statistics.stdev(rs)
    return statistics.fmean(rs) / s * len(rs) ** 0.5 if s > 0 else 0.0


def judge(rs: list[float]) -> str:
    if len(rs) < MIN_N:
        return "early"
    avg, t = statistics.fmean(rs), t_of(rs)
    if avg < 0 and (t <= LOSING_T or len(set(rs)) == 1):
        return "losing"
    return "earning" if avg >= EARN_R and t >= EARN_T else "unclear"


def add_up(
    kind: str, symbol: str, rows: list[Any], since: datetime | None = None
) -> dict[str, Any]:
    """One line of the table. `since`: trusted again by the owner then; only later calls judge."""
    follow = [r for r in rows if r["call"] != "WAIT"]
    wait = [r for r in rows if r["call"] == "WAIT"]
    rs = [r["r"] for r in one_at_a_time(
        r for r in follow if since is None or r["created_at"] > since)]  # fmt: skip
    return {
        "kind": kind, "symbol": symbol, "calls": len(follow),
        "right": sum(1 for r in follow if r["r"] > 0),
        "failed": sum(1 for r in follow if r["r"] <= 0),
        "missed": sum(1 for r in wait if r["r"] > 0),
        "saved": sum(1 for r in wait if r["r"] <= 0),
        "trades": len(rs), "avg_r": round(statistics.fmean(rs), 2) if rs else None,
        "total_r": round(sum(rs), 2), "verdict": judge(rs),
    }  # fmt: skip


async def _rows(pool: Any, now: datetime, days: int = DAYS) -> list[Any]:
    """The graded calls. STRONG alerts from before the 4h exits are left out: another rule."""
    return list(await pool.fetch(
        "SELECT source, symbol, idea_side, call, agree, against, confidence, r, created_at,"
        " graded_at, title, note, review FROM market_calls WHERE created_at > $1 AND r IS NOT NULL"
        " AND outcome IN ('target', 'stop', 'time') AND (source <> $2 OR exits IS NOT NULL)"
        " ORDER BY created_at", now - timedelta(days=days), STRONG,
    ))  # fmt: skip


async def table(pool: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    rows = await _rows(pool, now or datetime.now(UTC))
    trusted = {r["source"]: r["updated_at"] for r in await pool.fetch(
        "SELECT source, updated_at FROM alert_trust WHERE trusted")}  # fmt: skip
    groups: dict[tuple[str, str], list[Any]] = {}
    for r in rows:
        groups.setdefault((r["source"], r["symbol"]), []).append(r)
    out = []
    for (kind, sym), rs in sorted(groups.items()):
        since = [t for k in (kind, key(kind, sym)) if (t := trusted.get(k))]
        out.append(add_up(kind, sym, rs, max(since) if since else None))
    return out


def changes(rows: list[dict[str, Any]], doubted: dict[str, str]) -> list[dict[str, Any]]:
    """The kinds to doubt now."""
    return [
        {"source": key(g["kind"], g["symbol"]), "trusted": False, "why": (
            f"{g['kind']} calls on {g['symbol']} lost {g['avg_r']:+.2f}R a trade after fees over"
            f" {g['trades']} trades lately")}
        for g in rows
        if g["verdict"] == "losing" and g["kind"] not in doubted
        and key(g["kind"], g["symbol"]) not in doubted
    ]  # fmt: skip


async def worked_since(pool: Any) -> list[dict[str, Any]]:
    """Doubted kinds whose ideas earned after the doubt: to propose trusting again."""
    out = []
    for d in await pool.fetch("SELECT source, updated_at FROM alert_trust WHERE NOT trusted"):
        kind, _, sym = d["source"].partition(":")
        rows = await pool.fetch(
            "SELECT source, symbol, r, created_at, graded_at FROM market_calls WHERE source = $1"
            " AND ($2 = '' OR symbol = $2) AND created_at > $3 AND r IS NOT NULL"
            " AND coalesce(review, '') NOT LIKE $4 || '%'",  # a WAIT for the 1h is not its rule
            kind, sym, d["updated_at"], H1_HOLD,
        )  # fmt: skip
        rs = [r["r"] for r in one_at_a_time(rows)]
        if len(rs) >= TRUST_N and statistics.fmean(rs) >= EARN_R:
            out.append({"source": d["source"], "trusted": True, "why": (
                f"since it was doubted, its ideas made {statistics.fmean(rs):+.2f}R a trade after"
                f" fees over {len(rs)} trades")})  # fmt: skip
    return out


# ---------------------------------------------------------------- lessons from Claude's research


def _rec(kind: str, sym: str, side: str, agree: int, against: int, conf: str, ts: datetime,
         r: float = 0.0) -> Rec:  # fmt: skip
    """A call as the research filters see it. Its word is the idea's side: a lesson that is on turns
    the call itself into WAIT, and must keep matching."""
    return Rec("calls", kind, sym, side, ts, r, "BUY" if side == "buy" else "SELL", agree, against,
               conf)  # fmt: skip


def stops(rule: dict[str, Any], rec: Rec) -> bool:
    """Would this lesson make the call say WAIT?"""
    return matches(rec, rule) == (rule.get("mode") == "skip")


def rule_of(idea: dict[str, Any]) -> dict[str, Any] | None:
    """The part of a research idea that can become a lesson. The confidence is left out: a WAIT
    has none, so it could not be followed afterwards."""
    if idea.get("data") != "calls" or idea.get("call") == "WAIT" or idea.get("confidence"):
        return None
    rule = {k: idea[k] for k in FILTER_KEYS if idea.get(k) not in (None, [], "")}
    return {**rule, "mode": idea["mode"]} if rule else None


async def remember(pool: Any, ideas: list[dict[str, Any]], now: datetime | None = None) -> int:
    """Research ideas that held on past calls start their test on the calls to come."""
    n = 0
    for i in ideas:
        rule = rule_of(i) if i.get("test", {}).get("verdict") == "holds" else None
        if rule is None:
            continue
        said = json.dumps(rule, sort_keys=True)
        n += bool(await pool.fetchval(
            "INSERT INTO alert_lessons (title, why, rule, rule_key, found_at) VALUES ($1, $2,"
            " $3::jsonb, $3, $4) ON CONFLICT (rule_key) DO NOTHING RETURNING 1",
            str(i["title"])[:200], str(i.get("why") or "")[:500], said, now or datetime.now(UTC),
        ))  # fmt: skip
    return n


def judge_lesson(rule: dict[str, Any], rows: list[Any], days: float) -> tuple[str, str]:
    """(testing / on / dropped, the evidence) from the calls after the lesson was found."""
    follow = [r for r in rows if r["call"] != "WAIT"]
    out = [r for r in follow if stops(rule, _rec(
        r["source"], r["symbol"], r["idea_side"], r["agree"], r["against"], r["confidence"],
        r["created_at"]))]  # fmt: skip
    rs = [r["r"] for r in one_at_a_time(out)]
    if len(rs) < LESSON_N:
        if days >= LESSON_DAYS:
            return "dropped", f"only {len(rs)} such trades in {LESSON_DAYS} days"
        return "testing", f"{len(rs)} of {LESSON_N} later trades"
    said = f"{statistics.fmean(rs):+.2f}R a trade over {len(rs)} later trades"
    if len(out) > LESSON_SHARE * len(follow):
        return "dropped", f"it would stop most of the calls ({len(out)} of {len(follow)})"
    if statistics.fmean(rs) < 0 and (t_of(rs) <= LOSING_T or len(set(rs)) == 1):
        return "on", f"such calls lost {said}"
    if len(rs) >= LESSON_MAX_N or days >= LESSON_DAYS:
        return "dropped", f"not clearly losing: {said}"
    return "testing", f"so far {said}"


def _load(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


async def lessons(pool: Any) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT * FROM alert_lessons ORDER BY array_position(ARRAY['on', 'testing', 'off',"
        " 'dropped'], status), id DESC LIMIT 50"
    )
    return [{**dict(r), "rule": _load(r["rule"])} for r in rows]


async def test_lessons(pool: Any, now: datetime) -> list[dict[str, Any]]:
    """Judge the lessons under test. Returns the ones switched on now."""
    todo = [x for x in await lessons(pool) if x["status"] == "testing"]
    if not todo:
        return []
    rows = await _rows(pool, now)
    on = []
    for x in todo:
        status, note = judge_lesson(
            x["rule"], [r for r in rows if r["created_at"] > x["found_at"]],
            (now - x["found_at"]).total_seconds() / 86400,
        )  # fmt: skip
        got = await pool.fetchval(
            "UPDATE alert_lessons SET status = $2, note = $3, decided_at = CASE WHEN"
            " $2 = 'testing' THEN NULL ELSE $4::timestamptz END WHERE id = $1"
            " AND status = 'testing' RETURNING id", x["id"], status, note, now,
        )  # fmt: skip
        if got and status == "on":
            on.append({**x, "status": status, "note": note})
    return on


async def lesson_off(pool: Any, lid: int) -> bool:
    """The owner turns a lesson off: its calls say BUY / SELL again. It is not tried again."""
    return bool(await pool.fetchval(
        "UPDATE alert_lessons SET status = 'off', decided_at = now() WHERE id = $1"
        " AND status IN ('on', 'testing') RETURNING id", lid,
    ))  # fmt: skip


# ---------------------------------------------------------------- what an alert asks before it goes


@dataclass
class Guard:
    """What was learned, for the alerts being made now."""

    doubted: dict[str, str] = field(default_factory=dict)
    lessons: list[dict[str, Any]] = field(default_factory=list)

    def why(self, kind: str, symbol: str, side: str, v: dict[str, Any] | None = None,
            now: datetime | None = None) -> str:  # fmt: skip
        """Why a call of this kind should say WAIT ("" = nothing learned against it)."""
        for k in (kind, key(kind, symbol)):
            if k in self.doubted:
                return self.doubted[k]
        v = v or {}
        rec = _rec(kind, symbol, side, v.get("agree", 0), v.get("against", 0),
                   v.get("confidence", ""), now or datetime.now(UTC))  # fmt: skip
        for x in self.lessons:
            if stops(x["rule"], rec):
                return f"learned: {x['title']} ({x['note']})"
        return ""


async def guard(pool: Any) -> Guard:
    on = [x for x in await lessons(pool) if x["status"] == "on"]
    return Guard(await verdict.doubts(pool), on)


async def record_for(pool: Any, kind: str, symbol: str) -> str:
    """The kind's record on the symbol with its last results, for Claude's review of an alert."""
    rows = [r for r in await _rows(pool, datetime.now(UTC))
            if r["source"] == kind and r["symbol"] == symbol and r["call"] != "WAIT"]  # fmt: skip
    if not rows:
        return "none graded yet"
    g = add_up(kind, symbol, rows)
    last = "; ".join(f"{r['idea_side']} {r['created_at']:%d %b} {r['r']:+.1f}R" for r in rows[-5:])
    return (f"{g['right']} right, {g['failed']} failed, {g['avg_r']:+.2f}R a trade after fees"
            f" ({WORDS[g['verdict']]}). Last: {last}")  # fmt: skip


# ---------------------------------------------------------------- once a day


async def run(pool: Any, bus: Any = None, now: datetime | None = None) -> dict[str, Any]:
    """Count, doubt, propose, test the lessons; save the day's table."""
    from engine.analysis import tuneup
    from engine.common.trading.streams import ALERTS

    now = now or datetime.now(UTC)
    rows = await table(pool, now)
    acts = []
    for ch in changes(rows, await verdict.doubts(pool)):
        await verdict.doubt(pool, ch["source"], ch["why"], "learning")
        acts.append((f"doubt:{ch['source']}", f"{ch['source']} alerts now say WAIT", ch["why"]))
    for ch in await worked_since(pool):
        await tuneup.propose_trust(pool, bus, ch["source"], ch["why"])
    for x in await test_lessons(pool, now):
        await pool.execute(
            "INSERT INTO jarvis_changes (tool, symbol, summary, before, after) VALUES"
            " ('alert_lesson', $1, $2, '{\"status\": \"off\"}'::jsonb,"
            " '{\"status\": \"on\"}'::jsonb)",
            str(x["id"]), f"learned: {x['title']} ({x['note']}); such calls now say WAIT",
        )  # fmt: skip
        acts.append((f"lesson:{x['id']}", f"New lesson, such calls now say WAIT: {x['title']}",
                     x["note"]))  # fmt: skip
    note = "; ".join(a[1] for a in acts) or "no change"
    await pool.execute(
        "INSERT INTO alert_learning (day, ts, kinds, note) VALUES ($1, $2, $3::jsonb, $4)"
        " ON CONFLICT (day) DO UPDATE SET ts = $2, kinds = $3::jsonb, note = $4",
        now.date(), now, json.dumps(rows), note,
    )  # fmt: skip
    if bus is not None:
        for k, title, why in acts:
            await bus.publish_json(ALERTS, "jarvis.act", {
                "severity": "info", "agent": f"learning:{k}", "title": f"Learned: {title}",
                "note": f"{why}. The ideas are still graded. Undo: the Jarvis screen.",
            })  # fmt: skip
    return {"kinds": rows, "note": note, "acts": len(acts)}


async def maybe_run(pool: Any, bus: Any, now: datetime) -> dict[str, Any] | None:
    if now.hour < AT_UTC or await pool.fetchval(
        "SELECT 1 FROM alert_learning WHERE day = $1", now.date()
    ):
        return None
    return await run(pool, bus, now)


async def board(pool: Any) -> dict[str, Any]:
    """For the screen: counted now, with what is doubted and the lessons."""
    doubted = await verdict.doubts(pool)
    rows = [{**g, "doubted": doubted.get(g["kind"]) or doubted.get(key(g["kind"], g["symbol"]))}
            for g in await table(pool)]  # fmt: skip
    last = await pool.fetchrow("SELECT ts, note FROM alert_learning ORDER BY day DESC LIMIT 1")
    return {"days": DAYS, "min_trades": MIN_N, "kinds": rows, "doubted": doubted,
            "lessons": [{k: x[k] for k in ("id", "title", "why", "status", "note", "found_at")}
                        for x in await lessons(pool)],
            "last": dict(last) if last else None}  # fmt: skip


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    out = [f"What the alerts learned, last {b['days']} days (after fees, one trade at a time):"]
    for g in b["kinds"]:
        avg = "none followed" if g["avg_r"] is None else f"{g['avg_r']:+.2f}R x {g['trades']}"
        out.append(
            f"- {g['kind']} {g['symbol']}: {g['right']} right, {g['failed']} failed,"
            f" {g['missed']} missed, {g['saved']} losses avoided by WAIT; {avg}:"
            f" {'doubted, says WAIT' if g['doubted'] else WORDS[g['verdict']]}"
        )
    if not b["kinds"]:
        out.append("- no graded alerts yet")
    for x in b["lessons"]:
        if x["status"] in ("on", "testing"):
            out.append(f"Lesson #{x['id']} ({x['status']}): {x['title']} ({x['note']})")
    out.append(f"Last daily check: {b['last']['note']}." if b["last"] else "No daily check yet.")
    out.append("Learning only holds alerts back; it never makes one stronger or places anything.")
    return "\n".join(out)
