"""Jarvis's free brain: answers from the app's data without the AI, and learns more every day.

Trading questions repeat, so most of them need no AI (docs/JARVIS.md §8b). After the quick
answers (quick.py: price, positions, P&L, ...), a question is tried here, in this order:

1. The Time Machine: "odds if I short gold at 2650, stop 2660, target 2630" -> the `odds` tool.
2. Built-in rules (SEEDS) for read tools: report card, edge check, circuit breaker, ...
3. Learned answers (jarvis_learned): every night `train` looks at the questions the AI answered
   (typed or spoken, any language: compared as English words) and the read tools it used. A
   wording asked 2+ times that the AI answered with the same read tools every time (80%+)
   becomes a learned answer: next time those tools run and their text is the answer, $0.

Open questions ("why ...", "should I ...", "what if ...", advice, plans) always go to the AI,
and so does anything with an action: only `read` tools ever run here. The owner can switch a
learned answer off (it then stays off); a learned answer that the owner asks again with
"explain" or "why" simply goes to the AI.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.jarvis import indic, quick
from engine.jarvis import tools as T

MIN_SEEN = 2  # times a wording must have been asked
MIN_AGREE = 0.8  # share of those the AI answered with the same tools
MIN_WORDS = 2  # a key needs this many words (one word is too vague)
MATCH = 0.75  # word overlap (Jaccard) for a wording close to a learned one
DAYS = 60  # questions looked at when training
MAX_TOOLS = 3
ARG_KEYS = {"symbol", "scope"}  # the only arguments a learned answer may carry

# Advice, reasons, plans: the AI. (No "best" / "backtest" / "strategy" here: those are data.)
OPEN = re.compile(
    r"\b(why|should|shall|would|could|explain|analy[sz]e|what if|suggest|recommend|advice|"
    r"advise|opinion|think|predict|forecast|plan|improve|better|compare|fix|change|teach|"
    r"build|worth|good (time|idea))\b"
)
STOP = {
    "a", "an", "the", "is", "are", "am", "was", "were", "be", "do", "does", "did", "please",
    "can", "will", "you", "u", "me", "i", "to", "of", "for", "in", "on", "at", "and", "or",
    "it", "this", "that", "what", "whats", "what's", "show", "tell", "give", "let", "know",
    "about", "my", "our", "us", "how", "s", "now", "jarvis", "monkey", "hey", "ok", "okay",
    "there", "any", "some", "with", "much", "many", "get", "see", "check", "status", "current",
}  # fmt: skip
_SYM_WORDS = re.compile(r"\b(btc|bitcoin|btcusd|bit coin|gold|xau|xaut|xautusd|xauusd)\b")

# Built-in rules: (tool, pattern) on the English words; first match wins.
SEEDS: list[tuple[str, re.Pattern[str]]] = [
    ("report_card", re.compile(
        r"\breport ?card\b|\bwin ?rate\b|\bmy (stats|statistics|performance|results|record)\b|"
        r"\bhow am i doing\b|\blosing hours?\b|\bprofit factor\b")),
    ("edge_check", re.compile(r"\bedge\b|\bfading\b")),
    ("circuit_breaker", re.compile(r"\bcircuit ?breakers?\b")),
    ("guard_stats", re.compile(r"\b(entry )?guards?\b.*\b(blocked|block|saved|stats)\b|"
                               r"\bblocked (entries|trades)\b")),
    ("coach", re.compile(r"\bcoach\b|\bmy mistakes\b|\bwhat am i doing wrong\b")),
    ("my_day", re.compile(r"\bmy day\b|\bday so far\b|\bsummary of (the |my )?day\b")),
    ("health", re.compile(r"\bhealth ?check\b|\bsystem (status|health)\b|"
                          r"\b(services?|agents?)\b.*\b(ok|okay|up|running|down|health|healthy)\b")),
    ("backtest_results", re.compile(r"\bbacktest (results?|found|say)\b|\bbest strategy\b|"
                                    r"\bwhat did the backtest\b")),
    ("my_book", re.compile(r"\byour (own )?(paper )?(book|trades|record)\b|\bjarvis'?s? book\b")),
    # the signal records: free, whatever the subscription says
    ("idea_desk", re.compile(r"\bidea desk\b|\bclaude'?s? (own )?(ideas?|strateg(y|ies))\b|"
                             r"\bnew strategies\b")),
    ("shadow_account", re.compile(r"\bshadow (account|trades?)\b|\bmy habits\b.*\bcost\b|"
                                  r"\bleft (my|the) trades? alone\b")),
    ("lot_value", re.compile(r"\blots?\b.*\b(worth|value)\b|\b(worth|value) of (a|1|one) lot\b|"
                             r"\bhow many lots\b.*(\$|\bdollars?\b)")),
    ("paper_quality", re.compile(r"\bquality (trades? )?only\b|"
                                 r"\bonly (the )?(quality|best) (trades?|bots?)\b|"
                                 r"\b(few(er)?|no|less) paper trades?\b")),
    ("phone_alerts", re.compile(r"\b(strong[- ]only|only (strong|probable))\b|"
                                r"\b(which|what)\b.*\balerts?\b.*\b(phone|mattermost)\b|"
                                r"\bno (strong |probable )?alerts?\b")),
    ("missed_ideas", re.compile(r"\b(missed|skipped|alert[- ]only|not taken)\b.*\b(ideas?|trades?|"
                                r"alerts?|signals?)\b|\bwhat did i miss\b|"
                                r"\bideas?\b.*\bwould have\b")),
    ("exit_scoreboard", re.compile(r"\bscore ?board\b|\b(which|what|best)\b.*\bexits?\b.*"
                                   r"\b(ahead|best|winning|better|work\w*)\b|\bbest exits?\b")),
    ("self_improvement", re.compile(r"\bself[- ]?(improv\w*|learning)\b|"
                                    r"\bimprov\w* (yourself|itself|themselves)\b")),
    ("bot_journey", re.compile(r"\bphases?\b.*\bbots?\b|\bbots?\b.*\bphases?\b|"
                               r"\bbots?\b.*\b(improving|getting better)\b|"
                               r"\b(settings?|bots?)\b.*\bhistory\b|\bhistory of .*\bsettings?\b")),
    ("old_years", re.compile(r"\bold(er)? years\b|\b2020 to 2023\b|\bbots? (to|should i) pause\b|"
                             r"\bwhich bots? (lose|loses|lost|are losing)\b")),
    ("entry_tags", re.compile(r"\bentry tags?\b|\bfar from (a |the )?zones?\b")),
    ("quality_book", re.compile(r"\bquality (book|trades?|strateg(y|ies))\b|"
                                r"\bwider? stops?\b|\bconfluence with room\b|\bworst drops?\b")),
    ("alert_learning", re.compile(r"\balerts?\b.*\b(learn(ed|t|ing)?|right or wrong|correct)\b|"
                                  r"\blearn(ed|t|ing)?\b.*\balerts?\b|\blearning loop\b|"
                                  r"\bhow many (alerts?|ideas?|signals?)\b.*\b(right|correct|"
                                  r"failed|worked)\b")),
    ("chart_patterns", re.compile(r"\b(double|triple) (top|bottom)s?\b|\bhead (and|&) shoulders?\b|"
                                  r"\b(chart|reversal) patterns?\b|\bwedges?\b")),
    ("confirm_test", re.compile(r"\bconfirmation (test|signal|step)\b")),
    ("trade_box", re.compile(r"\b(trade|profit|risk|target|entry) box\b")),
    ("macd", re.compile(r"\bmacd\b")),
    ("strong_signals", re.compile(r"\bcalm(er)? months?\b|\b(strong|calm) signals?\b")),
    ("conviction_board", re.compile(r"\bconviction\b|\bstrong (buy|sell)s?\b|"
                                    r"\bscore\b.*\b(trade|signal)s?\b")),
    ("claude_signals", re.compile(r"\bclaude'?s? (signals?|calls?|buy|sell)\b|"
                                  r"\bbuy or sell signals?\b|\bstrategy of the week\b")),
    ("morning_verdict", re.compile(r"^(my |the |today'?s )?morning$|\bdaily verdict\b|"
                                   r"\bmorning (verdict|card|report|summary|update)\b|"
                                   r"\bhow (did|was) yesterday\b")),
    ("challenge_board", re.compile(r"\bchallenge\b|\bduel\b|\bscoreboard\b|\bwho is winning\b|"
                                   r"\bapp vs (me|my)\b")),
    ("research_notes", re.compile(r"\bresearch\b.*\b(ideas?|notes?|find|found|held)\b|"
                                  r"\bresearch\b$")),
    ("paper_changes", re.compile(r"\bpaper (changes|tuner|tuning|settings)\b|"
                                 r"\bwhat changed (in|on) paper\b|\bweekly review\b")),
    ("model_status", re.compile(r"\b(which|what) (ai |claude )?models?\b|"
                                r"\bmodels? (status|check|switch(es)?|in use)\b")),
    ("strategy_tuneup", re.compile(r"\btune[- ]?up\b|\bolder prices\b|"
                                   r"\btwo[- ]year (test|check)\b|"
                                   r"\bweekly (tune|test|backtest)\b")),
]  # fmt: skip

_NUM = r"(\d+(?:\.\d+)?)"
_ODDS = re.compile(r"\b(odds|time machine|chances?|probability)\b")
_ENTRY = re.compile(r"\b(?:at|entry|enter|from|price)\s+" + _NUM)
_STOP = re.compile(r"\b(?:stop(?: loss)?|sl)\s+(?:at\s+|of\s+)?" + _NUM)
_TARGET = re.compile(r"\b(?:target|tp|take profit)\s+(?:at\s+|of\s+)?" + _NUM)


@dataclass
class Hit:
    how: str  # "odds", "rule" or "learned"
    calls: list[dict[str, Any]] = field(default_factory=list)  # [{"tool": ..., "args": {...}}]
    route: int | None = None  # jarvis_learned id
    seen: int = 0


def english(text: str) -> str:
    t = re.sub(r"(?<=\d),(?=\d)", "", text)  # 2,650 -> 2650 (before commas become spaces)
    return indic.to_english(quick._clean(t))


def words(text: str) -> list[str]:
    """The words that tell questions apart: English, no symbol names, no filler."""
    t = _SYM_WORDS.sub(" ", english(text))
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:\.\d+)?", t):
        w = "#" if w[0].isdigit() else w
        if w not in STOP:
            out.append(w)
    return out


def key(text: str) -> str:
    return " ".join(sorted(set(words(text))))


def is_open(text: str) -> bool:
    return bool(OPEN.search(english(text)))


def learnable(text: str) -> bool:
    """A question a learned answer may stand for: closed, no numbers, 2+ words."""
    ws = words(text)
    return not is_open(text) and "#" not in ws and len(set(ws)) >= MIN_WORDS


def odds_call(text: str) -> dict[str, Any] | None:
    t = english(text)
    if not _ODDS.search(t):
        return None
    side = "buy" if re.search(r"\b(buy|long|go long)\b", t) else (
        "sell" if re.search(r"\b(sell|short|go short)\b", t) else None)  # fmt: skip
    sym = quick.symbol_of(t)
    e, s, g = _ENTRY.search(t), _STOP.search(t), _TARGET.search(t)
    if not (side and sym and e and s and g):
        return None
    args: dict[str, Any] = {"symbol": sym, "side": side, "entry": float(e.group(1)),
                            "stop": float(s.group(1)), "target": float(g.group(1))}  # fmt: skip
    h = re.search(_NUM + r"\s*(?:h|hr|hrs|hours?)\b", t)
    if h:
        args["hours"] = float(h.group(1))
    return {"tool": "odds", "args": args}


def _with_symbol(calls: list[dict[str, Any]], sym: str | None) -> list[dict[str, Any]]:
    out = []
    for c in calls:
        args = dict(c.get("args") or {})
        if sym and c.get("symbol"):
            args["symbol"] = sym
        out.append({"tool": c["tool"], "args": args})
    return out


async def match(pool: Any, text: str) -> Hit | None:
    """The free answer a question can have, or None (the AI answers it)."""
    o = odds_call(text)
    if o is not None:
        return Hit("odds", [o])
    if is_open(text):
        return None
    t = english(text)
    sym = quick.symbol_of(t)
    for tool, rule in SEEDS:
        if rule.search(t):
            return Hit("rule", [{"tool": tool, "args": {"symbol": sym} if sym else {}}])
    if not learnable(text):
        return None
    k = key(text)
    rows = await pool.fetch("SELECT id, key, calls, seen FROM jarvis_learned WHERE enabled")
    mine = set(k.split())
    best, score = None, 0.0
    for r in rows:
        theirs = set(str(r["key"]).split())
        j = len(mine & theirs) / len(mine | theirs)
        if j > score:
            best, score = r, j
    if best is None or score < MATCH:
        return None
    calls = json.loads(best["calls"]) if isinstance(best["calls"], str) else best["calls"]
    return Hit("learned", _with_symbol(calls, sym), int(best["id"]), int(best["seen"]))


async def answer(c: T.Ctx, hit: Hit) -> str:
    """Run the read tools of a hit; their text is the answer. Never anything but `read`."""
    parts = []
    for call in hit.calls[:MAX_TOOLS]:
        tool = T.BY_NAME.get(call["tool"])
        if tool is None or tool.tier != "read":
            raise ValueError(f"{call['tool']} is not a read tool")
        _tier, out, ok = await T.run_tool(c, call["tool"], call.get("args") or {})
        if not ok:
            raise ValueError(out)
        parts.append(out)
    return "\n\n".join(parts)


def how_text(hit: Hit) -> str:
    if hit.how == "learned":
        return f"learned from {hit.seen} earlier answers"
    return "Time Machine" if hit.how == "odds" else "built-in rule"


async def record(
    pool: Any, *, text: str, hit: Hit, answer_text: str, by: str, via: str,
    model: str = "none", cost_usd: float = 0.0,
) -> int:  # fmt: skip
    """A free answer as a finished task (shown in the feed, never queued for the AI)."""
    from engine.jarvis import engine as E

    tid = int(
        await pool.fetchval(
            "INSERT INTO jarvis_tasks (origin, trigger_kind, title, prompt, model, created_by,"
            " status, answer, started_at, finished_at, cost_usd, via)"
            " VALUES ('owner', 'learned', $1, $2, $5, $3, 'done', $4, now(), now(), $6, $7)"
            " RETURNING id",
            f"You asked: {text[:200]}", text, by, answer_text, model, cost_usd, via,
        )
    )  # fmt: skip
    if hit.route is not None:
        await pool.execute(
            "UPDATE jarvis_learned SET uses = uses + 1, last_used_at = now() WHERE id = $1",
            hit.route,
        )
    cost = "no AI, $0" if not cost_usd else f"translated by the small model, ${cost_usd:.4f}"
    tools = ", ".join(c["tool"] for c in hit.calls)
    await E.step(pool, tid, "answer", f"Free answer from the app's data ({how_text(hit)}:"
                 f" {tools}): {cost}", {"free": hit.how, "calls": hit.calls,
                                        "route": hit.route})  # fmt: skip
    return tid


# ------------------------------------------------------------------ training (every night)

_Q = re.compile(r"<question>\n(.*?)\n</question>", re.S)


def question_of(prompt: str) -> str | None:
    m = _Q.search(prompt or "")
    return m.group(1).strip() if m else None


def signature(steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool] | None:
    """The read tools an answer used, as a learned answer would run them, or None when it
    acted, used no tool, too many tools, or arguments a question cannot carry."""
    calls: list[dict[str, Any]] = []
    for s in steps:
        tool = T.BY_NAME.get(str(s.get("tool")))
        if tool is None or tool.tier != "read":
            return None
        args = dict(s.get("input") or {})
        if set(args) - ARG_KEYS:
            return None
        sym = "symbol" in args
        args.pop("symbol", None)
        c = {"tool": tool.name, "args": args, "symbol": sym}
        if c not in calls:
            calls.append(c)
    if not calls or len(calls) > MAX_TOOLS:
        return None
    return sorted(calls, key=lambda c: c["tool"]), any(c["symbol"] for c in calls)


@dataclass
class Trained:
    asked: int  # owner questions the AI answered, looked at
    usable: int  # closed questions answered with read tools only
    learned: list[str]  # keys new tonight
    refreshed: int

    def line(self) -> str:
        new = f": {', '.join(repr(k) for k in self.learned[:5])}" if self.learned else ""
        return (f"Training on {self.asked} questions the AI answered: {len(self.learned)} new"
                f" free answers{new}, {self.refreshed} refreshed.")  # fmt: skip


async def train(pool: Any, now: datetime | None = None) -> Trained:
    """Group the AI-answered questions of the last DAYS days by their words; a wording asked
    MIN_SEEN+ times and answered with the same read tools MIN_AGREE+ of them becomes (or
    refreshes) a learned answer. Code only, no AI."""
    now = now or datetime.now(UTC)
    tasks = await pool.fetch(
        "SELECT id, prompt, via FROM jarvis_tasks WHERE origin = 'owner' AND trigger_kind = 'ask'"
        " AND status = 'done' AND created_at > $1 ORDER BY id",
        now - timedelta(days=DAYS),
    )
    steps: dict[int, list[dict[str, Any]]] = {}
    acted: set[int] = set()
    if tasks:
        for s in await pool.fetch(
            "SELECT task_id, kind, detail FROM jarvis_steps WHERE task_id = ANY($1::bigint[])"
            " AND kind IN ('tool', 'act', 'error') ORDER BY id",
            [int(t["id"]) for t in tasks],
        ):
            tid = int(s["task_id"])
            if s["kind"] != "tool":
                acted.add(tid)
                continue
            d = s["detail"]
            d = json.loads(d) if isinstance(d, str) else (d or {})
            steps.setdefault(tid, []).append(d)
    groups: dict[str, list[tuple[str, str, str | None]]] = {}
    usable = 0
    for t in tasks:
        tid = int(t["id"])
        q = question_of(str(t["prompt"]))
        if not q or tid in acted or not learnable(q):
            continue
        sig = signature(steps.get(tid, []))
        if sig is None:
            continue
        usable += 1
        groups.setdefault(key(q), []).append((q, json.dumps(sig[0], sort_keys=True), t["via"]))
    learned, refreshed = [], 0
    for k, items in groups.items():
        top, n = Counter(s for _q, s, _v in items).most_common(1)[0]
        if len(items) < MIN_SEEN or n / len(items) < MIN_AGREE:
            continue
        examples = list(dict.fromkeys(q for q, s, _v in items if s == top))[-5:]
        voice = sum(1 for _q, s, v in items if s == top and v == "voice")
        new = await pool.fetchval(
            "INSERT INTO jarvis_learned (key, calls, examples, seen, agree, voice)"
            " VALUES ($1, $2::jsonb, $3, $4, $5, $6)"
            " ON CONFLICT (key) DO UPDATE SET calls = EXCLUDED.calls, examples = EXCLUDED.examples,"
            " seen = EXCLUDED.seen, agree = EXCLUDED.agree, voice = EXCLUDED.voice,"
            " trained_at = now() RETURNING (xmax = 0)",
            k, top, examples, len(items), n, voice,
        )  # fmt: skip
        if new:
            learned.append(k)
        else:
            refreshed += 1
    return Trained(len(tasks), usable, learned, refreshed)


async def stats(pool: Any, days: int = 7) -> dict[str, Any]:
    """The owner's questions of the last `days` days: answered free vs by the AI, voice vs text."""
    r = await pool.fetchrow(
        "SELECT count(*) AS asks,"
        " count(*) FILTER (WHERE trigger_kind IN ('quick', 'learned')) AS free,"
        " count(*) FILTER (WHERE trigger_kind = 'learned') AS learned,"
        " count(*) FILTER (WHERE trigger_kind = 'ask') AS ai,"
        " count(*) FILTER (WHERE via = 'voice') AS voice,"
        " coalesce(sum(cost_usd) FILTER (WHERE trigger_kind = 'ask'), 0) AS ai_usd"
        " FROM jarvis_tasks WHERE origin = 'owner' AND trigger_kind IN ('quick', 'learned', 'ask')"
        " AND created_at > now() - make_interval(days => $1)",
        days,
    )
    asks = int(r["asks"])
    return {
        "days": days, "asks": asks, "free": int(r["free"]), "learned": int(r["learned"]),
        "ai": int(r["ai"]), "voice": int(r["voice"]), "text": asks - int(r["voice"]),
        "ai_usd": round(float(r["ai_usd"]), 4),
        "free_pct": round(100 * int(r["free"]) / asks) if asks else None,
    }  # fmt: skip


async def learned_list(pool: Any) -> list[dict[str, Any]]:
    rows = await pool.fetch("SELECT * FROM jarvis_learned ORDER BY uses DESC, seen DESC, id")
    out = []
    for r in rows:
        calls = json.loads(r["calls"]) if isinstance(r["calls"], str) else r["calls"]
        out.append({
            "id": int(r["id"]), "key": r["key"], "tools": [c["tool"] for c in calls],
            "examples": list(r["examples"]), "seen": int(r["seen"]), "agree": int(r["agree"]),
            "voice": int(r["voice"]), "uses": int(r["uses"]), "enabled": bool(r["enabled"]),
            "learned_at": r["learned_at"].isoformat(),
            "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None,
        })  # fmt: skip
    return out


def summary(st: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """For Jarvis's `learned_answers` tool and the Mattermost line."""
    on = [i for i in items if i["enabled"]]
    head = (f"Last {st['days']} days: {st['asks']} questions from the owner"
            f" ({st['voice']} spoken, {st['text']} typed); {st['free']} answered free"
            f" ({st['free_pct'] if st['free_pct'] is not None else '-'}%), {st['ai']} by the AI"
            f" (${st['ai_usd']}). {len(on)} learned answers on,"
            f" {len(items) - len(on)} off.")  # fmt: skip
    lines = [f"- \"{i['examples'][-1] if i['examples'] else i['key']}\" -> {', '.join(i['tools'])}"
             f" (asked {i['seen']}x, used free {i['uses']}x{'' if i['enabled'] else ', OFF'})"
             for i in items[:15]]  # fmt: skip
    return "\n".join([head, *lines])
