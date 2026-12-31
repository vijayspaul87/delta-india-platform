"""Jarvis's screen-command reader: odd wording the browser's free reader missed ("can you get
the yellow metal up on the quarter-hour view") turned into a screen command by the smallest
model, in one short call (about $0.0001). It only reads; the browser runs the command.

Only short sentences that sound like a screen request get here (``looks_like_screen``); every
other question goes to Jarvis as before. Each reading is stored as a finished task (it counts
in the day's budget and shows in "Commands Jarvis had to guess")."""

from __future__ import annotations

import json
import re
from typing import Any

from engine.common import models, modelswitch

PAGES = [
    "/",
    "/positions",
    "/history",
    "/orders",
    "/news",
    "/journal",
    "/strategies",
    "/review",
    "/multichart",
    "/risk",
    "/settings",
    "/bot",
    "/jarvis",
    "/audit",
    "/server",
    "/trade",
]
RESOLUTIONS = ["1m", "5m", "7m", "10m", "15m", "30m", "1h", "2h", "4h", "1d"]
SWITCH = ["on", "off", "unchanged"]

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["chart", "page", "none"]},
        "symbol": {"type": "string", "enum": ["BTCUSD", "XAUTUSD", "none"]},
        "res": {"type": "string", "enum": [*RESOLUTIONS, "none"]},
        "full": {"type": "boolean"},
        "draw": {"type": "boolean"},
        "trend": {"type": "string", "enum": SWITCH},
        "zones": {"type": "string", "enum": SWITCH},
        "va": {"type": "string", "enum": SWITCH},
        "ob": {"type": "string", "enum": SWITCH},
        "smc": {"type": "string", "enum": SWITCH},
        "strong": {"type": "string", "enum": SWITCH},
        "patterns": {"type": "string", "enum": SWITCH},
        "macd": {"type": "string", "enum": SWITCH},
        "box": {"type": "string", "enum": SWITCH},
        "one": {"type": "string", "enum": SWITCH},
        "page": {"type": "string", "enum": [*PAGES, "none"]},
    },
    "required": [
        "kind",
        "symbol",
        "res",
        "full",
        "draw",
        "trend",
        "zones",
        "va",
        "ob",
        "smc",
        "strong",
        "patterns",
        "macd",
        "box",
        "one",
        "page",
    ],
    "additionalProperties": False,
}

SYSTEM = """You read one sentence from the owner of a trading app and decide whether it asks to
SEE something on the screen. The sentence may be in English, Hindi or Kannada (any script).
Answer only with the JSON the schema allows.

kind "chart": open a price chart. symbol BTCUSD (bitcoin, btc) or XAUTUSD (gold, xau, yellow
metal); res the timeframe (a "quarter hour" is 15m, "hourly" 1h, "daily" 1d; "none" if not said);
full true for full screen / maximised; draw true when the owner asks to draw or plot trendlines
(Jarvis draws them); trend/zones/va/ob/smc/strong/patterns/macd/box/one "on" or "off" when
asked to show or hide trendlines, supply-demand zones, value area / volume profile, order blocks,
smart money (SMC, fair value gaps, BOS / CHoCH, liquidity sweeps), STRONG or calm-month signals,
reversal patterns (double top, head and shoulders), the MACD, the trade box (the green and red box of the
running alert), else "unchanged"; one "on" for a clean chart with one signal only (hide the noise),
"off" to bring all the layers back.
kind "page": go to a page: / dashboard or home, /positions, /history (closed trades, P&L),
/orders, /news (and calendar), /journal, /strategies, /review (weekly review),
/multichart, /risk, /settings,
/bot (bots), /jarvis, /audit, /server, /trade.
kind "none": anything else: a question about the market, a fact (a price, "how many positions"),
an opinion, advice, a trade instruction. When unsure, "none".
Fields that do not apply: "none", false or "unchanged". The sentence may be English, Hindi or
Hinglish."""

_HINT = re.compile(
    r"\b(page|screen|tab|chart|charts|graph|candles?|view|open|show|see|look|bring|display|go|"
    r"take|pull|load|switch|navigate|launch|put|plot|draw|trend ?lines?|zones?|full ?screen|"
    r"smc|smart money|noise|one signal|clean|fvgs?|fair value gaps?|"
    r"kholo|dikhao|dikha|lagao|chalo|le chalo)\b"
)
_ADVICE = re.compile(
    r"\b(should i|buy|sell|long|short|enter|exit|close|cancel|place|order now|risk it|"
    r"withdraw|deposit|transfer)\b"
)
MAX_WORDS = 14


def looks_like_screen(text: str) -> bool:
    """A short sentence with a screen word and no trade instruction: worth one tiny call."""
    t = re.sub(r"[^\w\s&]", " ", text.lower())
    words = t.split()
    return 0 < len(words) <= MAX_WORDS and bool(_HINT.search(t)) and not _ADVICE.search(t)


def command(fields: dict[str, Any]) -> dict[str, Any] | None:
    """The browser's command from the model's fields, or None for "not a command"."""
    kind = fields.get("kind")
    if kind == "page":
        page = fields.get("page")
        return {"kind": "page", "path": page} if page in PAGES else None
    if kind != "chart":
        return None
    overlays = {
        k: fields.get(k) == "on"
        for k in ("trend", "zones", "va", "ob", "smc", "strong", "patterns", "macd", "box", "one")
        if fields.get(k) in ("on", "off")
    }
    sym = fields.get("symbol")
    res = fields.get("res")
    return {
        "kind": "chart",
        "symbol": sym if sym in ("BTCUSD", "XAUTUSD") else "BTCUSD",
        "res": res if res in RESOLUTIONS else None,
        "full": bool(fields.get("full")),
        "draw": bool(fields.get("draw")),
        "overlays": overlays,
    }


async def read(
    client: Any, model: str, text: str, pool: Any = None
) -> tuple[dict[str, Any] | None, Any, str]:
    """One structured call. Returns (command or None, usage, the model that answered). Raises on
    API errors."""
    r, used = await modelswitch.send(
        model,
        lambda m: client.messages.create(
            model=m,
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": f"<sentence>{text[:300]}</sentence>"}],
            **models.short_answer(m, 200),
        ),
        task="screen",
        pool=pool,
    )
    if r.stop_reason not in ("end_turn", "stop_sequence"):
        return None, r.usage, used
    raw = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
    try:
        fields = json.loads(raw)
    except ValueError:
        return None, r.usage, used
    return (command(fields) if isinstance(fields, dict) else None), r.usage, used


def describe(c: dict[str, Any]) -> str:
    if c["kind"] == "page":
        return f"open {c['path']}"
    bits = [
        f"{'gold' if c['symbol'] == 'XAUTUSD' else 'BTC'} {c['res'] or ''} chart".replace("  ", " ")
    ]
    if c.get("full"):
        bits.append("full screen")
    if c.get("draw"):
        bits.append("draw trendlines")
    bits += [f"{k} {'on' if on else 'off'}" for k, on in (c.get("overlays") or {}).items()]
    return "open " + ", ".join(bits)


async def record(
    pool: Any,
    *,
    text: str,
    said: str,
    how: str,
    by: str,
    model: str = "none",
    cost_usd: float = 0.0,
) -> int:
    """Store a guessed command as a finished task: ``how`` 'model' (the small model read it)
    or 'guess' (the owner said yes to "Did you mean …?")."""
    from engine.jarvis import engine as E

    kind = "screen" if how == "model" else "screen_guess"
    tid = int(
        await pool.fetchval(
            "INSERT INTO jarvis_tasks (origin, trigger_kind, title, prompt, model, created_by,"
            " status, answer, cost_usd, started_at, finished_at)"
            " VALUES ('owner', $1, $2, $3, $4, $5, 'done', $6, $7, now(), now()) RETURNING id",
            kind,
            f"Screen: {text[:200]}",
            text,
            model,
            by,
            said,
            cost_usd,
        )
    )
    note = (
        f"Read by the small model ({model}): {said}"
        if how == "model"
        else f"Guessed in the browser and confirmed: {said} (no AI, $0)"
    )
    await E.step(pool, tid, "answer", note, {"how": how})
    return tid


async def recent(pool: Any, limit: int = 20) -> list[dict[str, Any]]:
    """Latest distinct wordings the free reader missed, newest first."""
    rows = await pool.fetch(
        "SELECT DISTINCT ON (lower(prompt)) prompt, answer, trigger_kind, created_at"
        " FROM jarvis_tasks WHERE trigger_kind IN ('screen', 'screen_guess')"
        " ORDER BY lower(prompt), created_at DESC",
    )
    rows = sorted(rows, key=lambda r: r["created_at"], reverse=True)[:limit]
    return [
        {
            "text": r["prompt"],
            "command": r["answer"],
            "how": "model" if r["trigger_kind"] == "screen" else "guess",
            "at": r["created_at"].isoformat(),
        }
        for r in rows
    ]
