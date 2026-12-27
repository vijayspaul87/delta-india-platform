"""Quick answers: what the app already knows, answered from its own data, without the AI.

The owner asks Jarvis many small things ("BTC price?", "my positions", "today's P&L", "are
you awake") that are facts in the database, not questions that need thinking. 26 of them cost
$2.04 on one day (2026-12-19). These are matched here by plain rules and answered at once for
nothing; anything that asks for a view ("explain", "should I", "what do you think", "why ...",
"plan") goes to the AI as before. Starting a question with "think" (or "ask AI") always sends
it to the AI.

match() is pure (tested on many phrasings); answer() reads the same data as Jarvis's tools.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.common import models, modelswitch
from engine.jarvis import indic
from engine.jarvis import tools as T

log = logging.getLogger("jarvis.quick")
MAX_WORDS = 16  # longer questions are rarely a plain fact

KINDS = (
    "why_no_trades", "kill", "budget", "awake", "time", "positions", "orders", "pnl",
    "trades", "bots", "levels", "news", "story", "trend", "health", "price", "unclear",
)  # fmt: skip


@dataclass(frozen=True)
class Quick:
    kind: str
    symbol: str | None = None


_FORCE_AI = re.compile(r"^(think|ask ai|ask claude|deep|ai)\b")
_NEEDS_AI = re.compile(
    r"\b(explain|analy[sz]e|analysis|should (i|we)|shall (i|we)|would you|could you explain|"
    r"what do you think|your (view|opinion|take)|opinion|predict|prediction|forecast|advice|"
    r"advise|suggest|recommend|plan for|good (time|idea)|worth|compare|better|best|"
    r"teach|learn|improve|fix|build|change|backtest|test the|strategy|buy|sell|long|short|"
    r"go long|go short|enter|exit|why\b(?!.*\b(no|not|n't)\b))"
)
_SYMS = ((re.compile(r"\b(btc|bitcoin|btcusd|bit coin)\b"), "BTCUSD"),
         (re.compile(r"\b(gold|xau|xaut|xautusd|xauusd)\b"), "XAUTUSD"))  # fmt: skip

_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "why_no_trades",
        re.compile(
            r"\bwhy\b.*(\b(no|not|zero|nothing)\b|n't\b).*\b(trades?|orders?|entries|entry|positions?|"
            r"trading|buying|selling)\b|\bno trades\b"
            # Hindi / Kannada word order: "why today trade no"
            r"|\bwhy\b.*\b(trades?|trading|orders?)\b.*\b(no|nahi)\b"
        ),
    ),
    ("kill", re.compile(r"\bkill ?switch\b")),
    (
        "budget",
        re.compile(
            r"\b(budget|ai (cost|spend|bill)|how much (have )?you (spent|used)|spent today|"
            r"cost today|your (cost|spend))\b"
        ),
    ),
    (
        "awake",
        re.compile(
            r"^(are you (awake|there|up|listening|alive|ok|online|working)|hello|hi|hey|test(ing)?|"
            r"can you hear me|you there|wake up|good (morning|evening|afternoon|night))$"
        ),
    ),
    (
        "time",
        re.compile(
            r"\b(what time|time now|current time|what is the time|time is it)\b"
            r"|^(now )?time( now)?( (how much|kya|what))?( है| hai)?$|\b(kitne|how much) baje\b"
        ),
    ),
    ("positions", re.compile(r"\b(positions?|open trades?|holding|holdings|exposure)\b")),
    (
        "orders",
        re.compile(
            r"\b(open orders?|my orders?|working orders?|pending orders?|orders)\b"
            r"(?! ?blocks?)"
        ),
    ),
    (
        "pnl",
        re.compile(
            r"\b(p ?& ?l|p ?n ?l|pnl|profit|loss(es)?|equity|balance|account|wallet|"
            r"how much (did|have|am) (i|we) (make|made|making|lose|lost|losing|up|down)|"
            r"(am|are) (i|we) (up|down))\b"
        ),
    ),
    (
        "trades",
        re.compile(
            r"\b(trades? today|today'?s trades?|closed trades?|results?|win ?rate|"
            r"how (did|is|are) (the )?(bots?|autopilot|trades?) (do|doing|done|going))\b"
        ),
    ),
    ("bots", re.compile(r"\b(autopilot|auto pilot|bot status|is the bot|bots? running)\b")),
    (
        "story",
        re.compile(
            r"\bhappening\b|\b(what'?s|what is|whats) going on\b|\bwhat'?s up with\b"
            r"|\b(chart|market) (story|summary|read)\b"
            r"|\bsummar(y|ise|ize) (of )?(the |this )?chart\b"
            r"|\bread (the |this )?chart\b"
        ),
    ),
    ("levels", re.compile(r"\b(key levels?|levels?|supports?|resistances?)\b")),
    ("news", re.compile(r"\b(news|headlines?|calendar|events?|cpi|fomc|fed|nfp|data release)\b")),
    ("trend", re.compile(r"\b(trend|regime|bullish|bearish|direction|market mood)\b")),
    (
        "health",
        re.compile(
            r"\b(agents?|services?|health|system status|platform status|everything (ok|running|"
            r"fine|working)|is it running|status)\b"
        ),
    ),
    (
        "price",
        re.compile(
            r"\b(price|prices|trading at|how much is|rate|quote|where is|where's|what is|what's|"
            r"value|now|today)\b"
        ),
    ),
]


def _clean(text: str) -> str:
    t = text.lower().replace("\u2019", "'")
    t = re.sub(r"[?!.,:;\"\u201c\u201d]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(
        r"^(jarvis|monkey|hey jarvis|hey monkey|ok jarvis|ok monkey|please|hey)\s+", "", t
    ).strip()


def symbol_of(text: str) -> str | None:
    t = _clean(text)
    return next((s for re_, s in _SYMS if re_.search(t)), None)


# Only the wake word and greetings ("Jarvis", "hey Jarvis", "hello Jarvis"): Jarvis says it is
# listening, for free (each cost about $0.05 on the deep model before).
_CALL_WORDS = {
    "jarvis", "jervis", "javis", "jarves", "jarvish", "jarwis", "jaarvis", "jarviss", "jarvis's",
    "monkey", "monkey's", "monkeys", "monkee", "monky", "munkey", "mankey", "manki",
    "hey", "hi", "hello", "ok", "okay", "yo", "there", "you", "please", "namaste",
}  # fmt: skip


# Short replies that make sense after Jarvis's last answer ("yes", "why", "do it"): the AI.
_FOLLOW_UP = {
    "yes", "yeah", "yep", "yup", "no", "nope", "nah", "why", "how", "what", "when", "where", "who",
    "which", "more", "continue", "go", "ahead", "sure", "explain", "details", "detail", "again",
    "repeat", "stop", "cancel", "thanks", "thank", "do", "it", "that", "this", "both", "all",
    "retest", "test", "backtest", "run", "buy", "sell", "long", "short", "gold", "btc",
    "bitcoin", "xau", "plan", "today", "tomorrow", "haan", "nahi", "kyun", "kya", "theek",
    "achha", "ok", "okay", "summary", "summarise", "summarize", "elaborate", "example",
}  # fmt: skip


def match(text: str) -> Quick | None:
    """The quick answer a question asks for, or None (the AI answers it)."""
    words = re.sub(r"[?!.,:;\"\u201c\u201d]+", " ", text.lower()).split()
    if words and len(words) <= 4 and all(w in _CALL_WORDS for w in words):
        return Quick("awake", None)
    q = _match(text)
    # One or two words that are no known fact ("Sel Karen": the mic misheard) are not a
    # question worth a paid answer; Jarvis asks to hear it again. "think ..." still goes to the AI.
    rest = [w for w in words if w not in _CALL_WORDS]
    if (
        q is None
        and 0 < len(rest) <= 2
        and not _FORCE_AI.match(_clean(text))
        and not any(w in _FOLLOW_UP for w in rest)
        and all(w.isascii() for w in rest)
    ):
        return Quick("unclear", None)
    return q


# In the Ask window Claude answers. Only a short question for one plain number skips it: the
# app's own figure is exact and there at once.
_FACTS = {"price", "time", "budget", "kill", "orders", "pnl", "awake"}
_NOT_FACT = re.compile(
    r"\b(how|why|about|good|bad|ok|okay|hold|safe|risk|risky|close|will|can|move|next|"
    r"going|think|happen\w*)\b"
)
_PRICE_WORD = re.compile(r"\b(price|prices|quote|rate|trading at|how much is)\b")


def plain_fact(q: Quick | None, text: str) -> bool:
    """The question (as typed, without the chart's symbol added) only wants a number."""
    if q is None or q.kind not in _FACTS:
        return False
    t = indic.to_english(_clean(text))
    if q.kind == "price" and not _PRICE_WORD.search(t):
        return False
    t = t.replace("how much is", "").replace("how much", "")
    return len(t.split()) <= 6 and (q.kind == "awake" or not _NOT_FACT.search(t))


def _match(text: str) -> Quick | None:
    t = _clean(text)
    if not t or len(t.split()) > MAX_WORDS or _FORCE_AI.match(t):
        return None
    t = indic.to_english(t)  # Hindi / Kannada: the same rules on the English words
    sym = symbol_of(t)
    for kind, rule in _RULES:
        if not rule.search(t):
            continue
        if kind == "why_no_trades":
            return Quick(kind, sym)
        if _NEEDS_AI.search(t):
            return None
        if kind == "price" and sym is None and not re.search(r"\b(price|prices|quote|rate)\b", t):
            return None  # "what is ...", "now" alone: not about a price
        return Quick(kind, sym)
    if sym and len(t.split()) <= 3 and not _NEEDS_AI.search(t):
        return Quick("price", sym)  # "bitcoin?", "gold now"
    return None


# ------------------------------------------------------------------ answers


def _pct(a: float, b: float | None) -> str:
    if not b:
        return "-"
    return f"{(a - b) / b * 100:+.1f}%"


def _px(sym: str, v: float) -> str:
    return f"{v:,.2f}" if sym == "XAUTUSD" else f"{v:,.1f}"


NAME = {"BTCUSD": "Bitcoin", "XAUTUSD": "Gold"}


async def price(c: T.Ctx, sym: str) -> str:
    pool = c.pool
    now = datetime.now(UTC)
    row = await pool.fetchrow(
        "SELECT price, ts FROM mark_prices WHERE symbol = $1 ORDER BY ts DESC LIMIT 1", sym
    )
    if row is None:
        return f"No live price for {NAME[sym]} yet."
    p = float(row["price"])

    async def at(h: float) -> float | None:
        v = await pool.fetchval(
            "SELECT price FROM mark_prices WHERE symbol = $1 AND ts <= $2 ORDER BY ts DESC LIMIT 1",
            sym, now - timedelta(hours=h),
        )  # fmt: skip
        return float(v) if v is not None else None

    day = await pool.fetchrow(
        "SELECT max(price) AS hi, min(price) AS lo FROM mark_prices WHERE symbol = $1 AND ts > $2",
        sym, now - timedelta(hours=24),
    )  # fmt: skip
    out = (
        f"{NAME[sym]} is at {_px(sym, p)} ({row['ts']:%H:%M} UTC): {_pct(p, await at(1))} in the"
        f" last hour, {_pct(p, await at(24))} in 24 hours"
    )
    if day and day["hi"] is not None:
        out += f" (24 h range {_px(sym, float(day['lo']))} to {_px(sym, float(day['hi']))})"
    out += "."
    try:
        from engine.analysis import keylevels as levels

        strong = [x for x in await levels.load(pool, sym) if x.strong]
        above = min((x.price for x in strong if x.price > p), default=None)
        below = max((x.price for x in strong if x.price < p), default=None)
        if above is not None or below is not None:
            out += " Nearest strong levels:"
            if above is not None:
                out += f" resistance {_px(sym, above)}"
            if below is not None:
                out += f"{',' if above is not None else ''} support {_px(sym, below)}"
            out += "."
    except Exception:  # levels are a bonus
        log.debug("levels for %s", sym, exc_info=True)
    try:
        from engine.jarvis import desk

        r = await desk.regime(pool, sym)
        if r.score is not None:
            out += f" Daily trend: {r.zone} ({r.score:.0f}/100)."
    except Exception:
        log.debug("regime for %s", sym, exc_info=True)
    return out


async def pnl(c: T.Ctx) -> str:
    from engine.common.trading.limits import LimitStore
    from engine.common.trading.state import equity

    now = datetime.now(UTC)
    asset = (await LimitStore(c.pool).load(None)).pnl_asset
    eq_now, eq_day = await equity(c.pool, asset, now)
    upnl = float(
        await c.pool.fetchval("SELECT COALESCE(sum(unrealized_pnl), 0) FROM positions") or 0
    )
    out = []
    if eq_now is not None:
        ch = "" if eq_day is None else f", {float(eq_now - eq_day):+,.2f} today"
        out.append(f"Account equity {float(eq_now):,.2f} {asset}{ch}.")
    out.append(f"Open positions: {upnl:+,.2f} unrealized.")
    rows = await c.pool.fetch(
        "SELECT mode, count(*) AS n, coalesce(sum(r_mult), 0) AS r,"
        " coalesce(sum(pnl_usd), 0) AS usd,"
        " count(*) FILTER (WHERE r_mult > 0) AS won FROM bot_trades_shown"
        " WHERE closed_at >= date_trunc('day', now()) AND result IS DISTINCT FROM 'refused'"
        " GROUP BY mode ORDER BY mode"
    )
    for r in rows:
        out.append(
            f"Bots ({r['mode']}) today: {r['n']} closed, {r['won']} won,"
            f" {float(r['r']):+.2f}R, ${float(r['usd']):+,.2f}."
        )
    if not rows:
        out.append("No bot trades closed today.")
    return " ".join(out)


async def orders(c: T.Ctx) -> str:
    rows = await c.pool.fetch(
        "SELECT symbol, side, order_type, size, limit_price, stop_price, origin FROM orders"
        " WHERE state IN ('open', 'pending') ORDER BY created_at DESC LIMIT 15"
    )
    if not rows:
        return "No open orders."
    lines = [f"{len(rows)} open order{'s' if len(rows) > 1 else ''}:"]
    for r in rows:
        at = r["limit_price"] or r["stop_price"]
        lines.append(
            f"- {r['symbol']} {r['side']} {r['size']} {r['order_type'].replace('_', ' ')}"
            + (f" at {float(at):,.1f}" if at is not None else "")
            + f" ({r['origin']})"
        )
    return "\n".join(lines)


async def budget(c: T.Ctx, limit: float) -> str:
    from engine.jarvis import engine as E

    spent = await E.spent_today(c.pool)
    n = await c.pool.fetchval(
        "SELECT count(*) FROM jarvis_tasks WHERE trigger_kind = 'quick'"
        " AND created_at >= date_trunc('day', now())"
    )
    return (
        f"Today's AI spend: ${spent:.2f} of ${limit:g} (resets at midnight UTC, 5:30 IST)."
        f" {n} quick answers today cost nothing."
    )


# Fixed answers in Hindi and Kannada (free); the other answers are data, translated by the
# small model when the owner speaks Hindi / Kannada (translate()).
SAID = {
    "unclear": {
        "en": "Sorry, I didn't catch that. Say the whole question again, or start with"
        ' "think" if a short one needs my view.',
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। पूरा सवाल फिर से बोलिए, या मेरी राय चाहिए तो"
        ' "सोचो" से शुरू कीजिए।',
        "kn": "ಕ್ಷಮಿಸಿ, ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ಪೂರ್ತಿ ಪ್ರಶ್ನೆಯನ್ನು ಮತ್ತೆ ಹೇಳಿ, ಅಥವಾ ನನ್ನ ಅಭಿಪ್ರಾಯ ಬೇಕಾದರೆ"
        ' "ಯೋಚಿಸು" ಎಂದು ಶುರು ಮಾಡಿ.',
    },
    "awake": {
        "en": "Yes, I'm here. Prices, positions, orders, P&L, levels, news and the bots' results"
        ' come straight from the app\'s data, instantly and free. Start with "think" when'
        " you want my view.",
        "hi": "हाँ, मैं यहाँ हूँ। कीमत, पोजीशन, ऑर्डर, P&L, लेवल, न्यूज़ और बॉट्स के नतीजे मैं ऐप के"
        ' डेटा से तुरंत और मुफ़्त बताता हूँ। मेरी राय चाहिए तो "सोचो" से शुरू कीजिए।',
        "kn": "ಹೌದು, ನಾನು ಇಲ್ಲಿದ್ದೇನೆ. ಬೆಲೆ, ಪೊಸಿಷನ್, ಆರ್ಡರ್, P&L, ಲೆವೆಲ್, ನ್ಯೂಸ್ ಮತ್ತು ಬಾಟ್‌ಗಳ ಫಲಿತಾಂಶ"
        ' ಆ್ಯಪ್‌ನ ಡೇಟಾದಿಂದ ತಕ್ಷಣ, ಉಚಿತವಾಗಿ. ನನ್ನ ಅಭಿಪ್ರಾಯ ಬೇಕಾದರೆ "ಯೋಚಿಸು" ಎಂದು ಶುರು ಮಾಡಿ.',
    },
    "time": {
        "en": "It's {ist} in India ({utc} UTC), {day}.",
        "hi": "भारत में अभी {ist} बजे हैं ({utc} UTC), {day}।",
        "kn": "ಭಾರತದಲ್ಲಿ ಈಗ ಸಮಯ {ist} ({utc} UTC), {day}.",
    },
    "kill_on": {
        "en": "The kill switch is ON: {reason}.",
        "hi": "किल स्विच ON है: {reason}।",
        "kn": "ಕಿಲ್ ಸ್ವಿಚ್ ON ಆಗಿದೆ: {reason}.",
    },
    "kill_off": {
        "en": "The kill switch is off.",
        "hi": "किल स्विच बंद है।",
        "kn": "ಕಿಲ್ ಸ್ವಿಚ್ ಆಫ್ ಆಗಿದೆ.",
    },
}
FIXED = ("unclear", "awake", "time", "kill")  # answered in the owner's language for free


async def answer(c: T.Ctx, q: Quick, *, daily_usd: float = 3.0, lang: str = "en") -> str:
    syms = [q.symbol] if q.symbol else list(T.SYMBOLS)
    a = {"symbol": q.symbol} if q.symbol else {}
    lg = lang if lang in ("hi", "kn") else "en"
    if q.kind == "price":
        return "\n".join([await price(c, s) for s in syms])
    if q.kind in ("unclear", "awake"):
        return SAID[q.kind][lg]
    if q.kind == "time":
        now = datetime.now(UTC)
        ist = now + timedelta(hours=5, minutes=30)
        return SAID["time"][lg].format(
            ist=f"{ist:%H:%M}", utc=f"{now:%H:%M}", day=f"{ist:%A %d %B}"
        )
    if q.kind == "budget":
        return await budget(c, daily_usd)
    if q.kind == "kill":
        from engine.common.trading.killswitch import get_kill_state

        k = await get_kill_state(c.pool)
        return SAID["kill_on" if k.active else "kill_off"][lg].format(reason=k.reason)
    if q.kind == "positions":
        return await T.positions(c, {})
    if q.kind == "orders":
        return await orders(c)
    if q.kind == "pnl":
        return await pnl(c)
    if q.kind == "trades":
        return await T.trades(c, {"days": 1, **a})
    if q.kind == "bots":
        return await T.bots(c, {})
    if q.kind == "levels":
        return "\n\n".join([await T.key_levels(c, {"symbol": s}) for s in syms])
    if q.kind == "news":
        return await T.news(c, {"hours": 12})
    if q.kind == "story":
        return "\n\n".join([await T.chart_story(c, {"symbol": s}) for s in syms])
    if q.kind == "trend":
        return await T.regime(c, a)
    if q.kind == "health":
        return await T.health(c, {})
    if q.kind == "why_no_trades":
        return "\n\n".join([await T.why_no_trades(c, {"symbol": s, "hours": 24}) for s in syms])
    raise ValueError(f"unknown quick answer {q.kind}")


TRANSLATE = (
    "Translate this answer from a trading app into simple spoken {lang}, as one would say it"
    " aloud to the owner. Keep symbols (BTCUSD, XAUTUSD), prices, numbers, R values, times and"
    " common trading words (stop, target, long, short, P&L) as they are. Keep every fact; add"
    " nothing. Reply with the translation only."
)
LANG_NAME = {"hi": "Hindi (Devanagari script)", "kn": "Kannada (Kannada script)"}


async def translate(
    client: Any, model: str, text: str, lang: str, pool: Any = None
) -> tuple[str, Any, str]:
    """A data answer in Hindi / Kannada: one short call to the small model (about $0.001).
    Returns (text, usage, the model that answered); raises on API errors (the caller keeps the
    English)."""
    r, used = await modelswitch.send(
        model,
        lambda m: client.messages.create(
            model=m,
            system=TRANSLATE.format(lang=LANG_NAME[lang]),
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": f"<answer>{text[:5000]}</answer>"}],
            **models.short_answer(m, 1500),
        ),
        task="translate",
        pool=pool,
    )
    out = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
    if r.stop_reason not in ("end_turn", "stop_sequence") or not out.strip():
        return text, r.usage, used
    return out.strip(), r.usage, used


async def record(
    pool: Any, *, text: str, q: Quick, answer_text: str, by: str, model: str = "none",
    cost_usd: float = 0.0,
) -> int:  # fmt: skip
    """Store a quick answer as a finished task (it shows in the feed; never queued, so the AI
    worker never picks it up), with one step saying it was free."""
    from engine.jarvis import engine as E

    tid = int(
        await pool.fetchval(
            "INSERT INTO jarvis_tasks (origin, trigger_kind, title, prompt, model, created_by,"
            " status, answer, started_at, finished_at, cost_usd)"
            " VALUES ('owner', 'quick', $1, $2, $5, $3, 'done', $4, now(), now(), $6) RETURNING id",
            f"You asked: {text[:200]}",
            text,
            by,
            answer_text,
            model,
            cost_usd,
        )
    )
    how = "no AI, $0" if not cost_usd else f"translated by the small model, ${cost_usd:.4f}"
    await E.step(
        pool, tid, "answer", f"Quick answer from the app's data ({q.kind}): {how}",
        {"kind": q.kind, "symbol": q.symbol},
    )  # fmt: skip
    return tid
