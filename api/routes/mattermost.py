"""Mattermost integration: slash commands, setup buttons and the order confirmation dialog.

Slash commands (Request URL http://api:8000/integrations/mattermost/command, over the
internal Docker network; Mattermost needs ALLOWEDUNTRUSTEDINTERNALCONNECTIONS=api):
  /trend [btc|eth]            multi-timeframe chart read (read-only)
  /entry [btc|eth]            short-term entry setup with Place order / Skip buttons
  /entry confirm <id> <code>  fallback when the code dialog cannot open
  /close [btc|eth]            close that whole position (reduce-only market; no code)
  /deploy                     server version + new commits; Deploy latest asks for the code
  /deploy confirm <code>      fallback when the code dialog cannot open
  /bot                        auto-trading bot: status; /bot off | paper (at once);
                              /bot live, /bot risk N, /bot trades N (raising) need the code
Commands are authenticated by their token(s) (MATTERMOST_COMMAND_TOKEN, comma-separated).

Buttons (action URL .../action) carry an HMAC-signed context (engine/common/mmactions.py).
Place order opens a dialog asking for the authenticator code of MATTERMOST_TRADER; only a
valid code submits the order, as an intent that goes Risk -> Execution like any other
(origin "mattermost", size = the Risk page's default order size, SL / TP from the setup).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from api.deps import AppState, jload, state
from api.routes.deploy import STALE, DeployRefused, queue_deploy
from engine.agents.alerts.botreport import build_bot_report
from engine.agents.alerts.weekly import build_weekly
from engine.agents.setups import setup_buttons
from engine.agents.setups.bot import Bot
from engine.analysis import ai, tradereview
from engine.analysis.entry import load_setup
from engine.analysis.trend import load_report
from engine.common import claudecli
from engine.common.mmactions import action_key, button, sign, verify
from engine.common.mmformat import alert_message, setup_message, trend_message
from engine.common.trading.audit import audit
from engine.common.trading.intents import IntentStore
from engine.common.trading.limits import LimitStore, live_environment
from engine.common.trading.models import Action, OrderIntent, OrderKind
from engine.common.trading.orders import split_refusal
from engine.common.trading.state import latest_mark
from engine.common.trading.streams import ALERTS, submit_intent
from engine.jarvis import engine as jarvis_engine
from engine.jarvis import quick as jarvis_quick
from engine.jarvis import tools as jarvis_tools

log = logging.getLogger("api.mattermost")
router = APIRouter(tags=["mattermost"])
SYMBOLS = {"btc": "BTCUSD", "btcusd": "BTCUSD", "eth": "ETHUSD", "ethusd": "ETHUSD"}
HELP = (
    "**/trend** [btc|eth] chart read · **/entry** [btc|eth] entry setup with buttons ·"
    " **/close** [btc|eth] close that position · **/deploy** update the server ·"
    " **/bot** auto-trading bot · **/ask** <question> AI analyst (read-only; it sees the"
    " last day's idea alerts: `/ask why the last sell idea?`) ·"
    " **/ask trade** <journal key> <question> about one trade (kept in its journal) ·"
    " **/ask paper** review of the bot's paper results ·"
    " **/bot report** [week|month] auto-trading results table ·"
    " **/jarvis** <question> ask Jarvis, the operator (`/jarvis` alone: what it is doing) ·"
    " **/entry confirm** <id> <code> place a setup when the code dialog does not open.\n"
    "Rule-based, not advice. Orders always go through Risk; placing one needs your"
    " authenticator code. Full list with examples: app → Commands."
)
PER_MIN = 20
TOTP_FAILS = 5
CLOSE_TTL_S = 7 * 24 * 3600


def _private(text: str) -> dict[str, Any]:
    return {"response_type": "ephemeral", "text": text}


def _params(request: Request, body: bytes) -> dict[str, str]:
    """Slash command fields from the query string (GET), a form body or a JSON body."""
    out = dict(request.query_params.items())
    if "json" in request.headers.get("content-type", ""):
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            data = {}
        if isinstance(data, dict):
            out.update({k: str(v) for k, v in data.items()})
    else:
        out.update({k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()})
    return out


def _token_ok(st: AppState, request: Request, form: dict[str, str]) -> bool:
    tokens = [t.strip() for t in st.settings.mattermost_command_token.split(",") if t.strip()]
    auth = request.headers.get("authorization", "")
    sent = auth[6:].strip() if auth.lower().startswith("token ") else form.get("token", "")
    ok = any(hmac.compare_digest(sent.encode(), t.encode()) for t in tokens)
    if not ok:
        log.warning(
            "slash command refused",
            extra={
                "reason": "no token" if not sent else f"token mismatch (length {len(sent)})",
                "content_type": request.headers.get("content-type", ""),
                "method": request.method,
            },
        )
    return ok


def _user_ok(st: AppState, who: dict[str, Any]) -> bool:
    """With MATTERMOST_ALLOWED_USERS set, only those users' commands and buttons count."""
    allowed = {
        u.strip().lstrip("@").lower()
        for u in st.settings.mattermost_allowed_users.split(",")
        if u.strip()
    }
    if not allowed:
        return True
    sent = {str(who.get(k) or "").lstrip("@").lower() for k in ("user_name", "user_id")} - {""}
    ok = bool(sent & allowed)
    if not ok:
        log.warning("mattermost user refused", extra={"user": sorted(sent)})
    return ok


async def _rate_ok(st: AppState, name: str, per_min: int = PER_MIN) -> bool:
    key = f"{st.bus.prefix}mm:rate:{name}"
    n = await st.bus.redis.incr(key)
    if n == 1:
        await st.bus.redis.expire(key, 60)
    return int(n) <= per_min


def _action_url(st: AppState) -> str:
    return f"{st.settings.api_internal_url}/integrations/mattermost/action"


# ------------------------------------------------------------------ orders


async def _wait_final(st: AppState, intent_id: Any, wait_s: float = 6) -> dict[str, Any]:
    store = IntentStore(st.pool)
    deadline = time.monotonic() + wait_s
    rec = await store.get(intent_id)
    while rec is not None and not rec.status.final and time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        rec = await store.get(intent_id)
    return rec.summary() if rec else {"status": "unknown"}


async def place_setup(st: AppState, setup: dict[str, Any], actor: str) -> dict[str, Any]:
    """Submit a setup as a limit order with its bracket; Risk decides."""
    symbol = str(setup["symbol"])
    size = (await LimitStore(st.pool).load(symbol)).default_order_size
    if size <= 0:
        return {
            "status": "refused",
            "reject_reason": "Mattermost orders are off (Default order size is 0): app → Risk"
            " → Order size → set a small Default order size to place real orders from here",
        }
    intent = OrderIntent.create(
        "mattermost",
        Action.PLACE,
        symbol,
        idempotency_key=f"mm:setup:{setup['id']}",
        side=setup["side"],
        size=size,
        kind=OrderKind.LIMIT,
        limit_price=Decimal(str(setup["entry"])),
        bracket_stop_loss_price=Decimal(str(setup["stop_loss"])),
        bracket_take_profit_price=Decimal(str(setup["take_profit"])),
    )
    rec, created = await submit_intent(st.pool, st.bus, intent, actor=actor)
    if created:
        await audit(
            st.pool,
            actor,
            "mattermost.place",
            str(intent.id),
            details={"symbol": symbol, "setup": setup, "size": size},
        )
    return await _wait_final(st, rec.intent.id) | {"size": size, "replayed": not created}


async def close_symbol(st: AppState, symbol: str, actor: str, percent: int = 100) -> dict[str, Any]:
    size = await st.pool.fetchval("SELECT size FROM positions WHERE symbol = $1", symbol)
    why = split_refusal(int(size or 0), Decimal(percent))
    if why:  # e.g. 50 % of 1 contract: refused here, nothing is sent
        return {"status": "refused", "reject_reason": why}
    intent = OrderIntent.create(
        "mattermost",
        Action.CLOSE_POSITION,
        symbol,
        idempotency_key=f"mm:close:{symbol}:{percent}:{int(time.time()) // 30}",
        percent=Decimal(percent),
    )
    rec, created = await submit_intent(st.pool, st.bus, intent, actor=actor)
    if created:
        await audit(st.pool, actor, "mattermost.close", str(intent.id), details={"symbol": symbol})
    return await _wait_final(st, rec.intent.id)


def _result_text(r: dict[str, Any], what: str) -> str:
    st = r.get("status")
    if st == "done":
        return f":white_check_mark: {what}: done."
    if st in ("rejected", "refused"):
        return f":no_entry: {what} refused: {r.get('reject_reason') or r.get('error')}"
    if st == "failed":
        err = str(r.get("error") or "")
        if "immediate_execution_stop_order" in err:
            return (
                f":x: {what}: the exchange refused it because price is at or past that stop"
                " (it would trigger at once). Try again once the trade is further in profit."
            )
        return f":x: {what} failed at the exchange: {err}"
    return f":hourglass: {what}: {st} (follow it in the app or the next alerts)."


async def _check_code(st: AppState, code: str) -> str | None:
    """None when the authenticator code is valid, else the reason."""
    name = st.settings.mattermost_trader
    if not name:
        return "MATTERMOST_TRADER is not set on the server"
    fails_key = f"{st.bus.prefix}mm:totp:fails"
    if int(await st.bus.redis.get(fails_key) or 0) >= TOTP_FAILS:
        return "too many wrong codes: wait 10 minutes"
    user = await st.auth.get_user(name)
    if user is None or not code.strip().isdigit():
        ok = False
    else:
        ok = await st.auth.verify_totp(user, code.strip())
    if ok:
        return None
    n = await st.bus.redis.incr(fails_key)
    if n == 1:
        await st.bus.redis.expire(fails_key, 600)
    return "wrong or already used code"


async def _confirm_and_place(st: AppState, setup: dict[str, Any], code: str, who: str) -> str:
    why = await _check_code(st, code)
    if why:
        await audit(
            st.pool,
            f"mattermost:{who}",
            "mattermost.code_refused",
            setup.get("id"),
            details={"reason": why},
        )
        return f":no_entry: Not placed: {why}."
    r = await place_setup(st, setup, f"mattermost:{who}")
    await _announce(st, setup, r)
    side = "LONG" if setup["side"] == "buy" else "SHORT"
    return _result_text(r, f"{side} {r.get('size', '')} {setup['symbol']} @ {setup['entry']:,.1f}")


# ------------------------------------------------------------------ slash commands


@router.api_route(
    "/integrations/mattermost/command", methods=["GET", "POST"], include_in_schema=False
)
async def command(request: Request, st: AppState = Depends(state)) -> JSONResponse:  # noqa: B008
    if not st.settings.mattermost_command_token:
        return JSONResponse({"error": "not_found"}, status_code=404)
    body = await request.body()
    if len(body) > 8192:
        return JSONResponse(_private("Request too large."), status_code=413)
    form = _params(request, body)
    if not _token_ok(st, request, form):
        return JSONResponse(_private("Not allowed."), status_code=401)
    if not _user_ok(st, form):
        return JSONResponse(_private("Not allowed: this account may not use the trading bot."))
    if not await _rate_ok(st, "command"):
        return JSONResponse(_private("Too many requests, try again in a minute."))
    raw_text = form.get("text", "").strip()
    args = raw_text.lower().split()
    cmd = form.get("command", "/trend").strip().lower().lstrip("/") or "trend"
    if cmd == "ask" or (cmd == "trend" and args[:1] == ["ask"]):
        question = raw_text[3:].strip() if cmd == "trend" else raw_text
        who_ = form.get("user_name") or form.get("user_id") or "unknown"
        return JSONResponse(await _ask_command(st, question, who_, form.get("response_url", "")))
    if cmd == "jarvis" or (cmd == "trend" and args[:1] == ["jarvis"]):
        text = raw_text[6:].strip() if cmd == "trend" else raw_text
        who_ = form.get("user_name") or form.get("user_id") or "unknown"
        return JSONResponse(await _jarvis_command(st, text, who_))
    if cmd == "trend" and args and args[0] in ("entry", "close", "deploy", "bot"):
        cmd, args = args[0], args[1:]
    who = form.get("user_name") or form.get("user_id") or "unknown"
    if args and args[0] in ("help", "?"):
        return JSONResponse(_private(HELP))
    if cmd == "entry" and args[:1] == ["confirm"]:
        if len(args) != 3:
            return JSONResponse(_private("Use: /entry confirm <setup id> <code>"))
        tok = await st.bus.redis.get(f"{st.bus.prefix}mm:pending:{args[1]}")
        data = verify(
            await action_key(st.bus), tok.decode() if isinstance(tok, bytes) else str(tok or "")
        )
        if not data:
            return JSONResponse(_private("That setup has expired or was never offered."))
        return JSONResponse(_private(await _confirm_and_place(st, data["setup"], args[2], who)))
    if cmd == "deploy":
        return JSONResponse(await _deploy_command(st, args, who))
    if cmd == "bot":
        return JSONResponse(await _bot_command(st, args, who))
    symbol = SYMBOLS.get(args[0] if args else "btc")
    if symbol is None:
        return JSONResponse(_private(f"Unknown symbol. {HELP}"))
    if cmd == "close":
        r = await close_symbol(st, symbol, f"mattermost:{who}")
        return JSONResponse(
            {"response_type": "in_channel", "text": _result_text(r, f"Close {symbol} position")}
        )
    if cmd == "entry":
        s, size = await load_setup(st.pool, symbol)
        actions = await setup_buttons(st.bus, s, _action_url(st)) if s.tradable else None
        return JSONResponse(
            {
                "response_type": "in_channel",
                **setup_message(s.to_dict(), actions, size, live=live_environment()),
            }
        )
    report = await load_report(st.pool, symbol)
    if report is None:
        return JSONResponse(_private(f"Not enough {symbol} candles stored yet."))
    return JSONResponse(trend_message(report))


# ------------------------------------------------------------------ AI analyst (/ask)

_ASK_TASKS: set[asyncio.Task[None]] = set()
ASK_DEFAULT = "Give me a short market read and the best setup to watch now, if any."
# /ask paper: review of the bot's paper results (Bot page -> Analysis has the numbers)
ASK_PAPER = (
    "Review my bot's paper-trading results per strategy: which are working, which are not and"
    " why (side, time of day, entry kind), how they compare with their backtests, and which,"
    " if any, is ready for live_small. Be specific and short."
)


def _response_url(st: AppState, url: str) -> str | None:
    """Mattermost's delayed-reply URL, sent to the internal Mattermost (never elsewhere)."""
    try:
        u = urlsplit(url)
    except ValueError:
        return None
    if not u.path.startswith("/hooks/commands/") or not st.settings.mattermost_internal_url:
        return None
    return st.settings.mattermost_internal_url.rstrip("/") + u.path


async def _ask_command(st: AppState, question: str, who: str, response_url: str) -> dict[str, Any]:
    if not claudecli.ai_on(st.settings):
        return _private(
            "The AI analyst is off: put CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`) or"
            " ANTHROPIC_API_KEY in the server's .env and run"
            " `bash scripts/server.sh up`."
        )
    if question.strip().lower() in ("paper", "bot", "results", "review"):
        question = ASK_PAPER
    question = (question or ASK_DEFAULT)[:1000]
    day = datetime.now(UTC).strftime("%Y%m%d")
    key = f"{st.bus.prefix}ai:count:{day}"
    n = await st.bus.redis.incr(key)
    await st.bus.redis.expire(key, 2 * 86400)
    if n > st.settings.ai_daily_limit:
        return _private(f"Daily limit of {st.settings.ai_daily_limit} AI questions reached.")
    await audit(st.pool, f"mattermost:{who}", "ai.ask", None, details={"question": question})

    # "/ask trade <journal key> <question>": about one trade, kept on that trade's journal
    words = question.split()
    trade_key = words[1] if len(words) >= 2 and words[0].lower() == "trade" else None
    if trade_key:
        question = " ".join(words[2:]) or "Why did this trade work or fail, and what to change?"

    async def answer() -> dict[str, Any]:
        facts = await tradereview.facts_for_key(st.pool, trade_key) if trade_key else None
        if trade_key and facts is None:
            return _private(f"No trade `{trade_key}` in the journal.")
        if facts is not None:
            try:
                text, model = await tradereview.ask_trade(st.settings, st.pool, facts, question)
                ok = True
            except tradereview.ReviewError as e:
                text, model, ok = f"The AI analyst failed: {e}.", "", False
        else:
            a = await ai.ask(st.settings, st.pool, question)
            text, model, ok = a.text, a.model, a.ok
        if ok:  # every answer is kept in the journal (Journal -> Analysis, or on the trade)
            await tradereview.save_question(
                st.pool, facts, question, text, model, f"mattermost:{who}"
            )
        head = f":brain: **{who} asked:** {question}\n\n"
        foot = "\n\n_AI analysis, read-only: it never places orders. Saved to the journal._"
        return {"response_type": "in_channel", "text": head + text + foot}

    url = _response_url(st, response_url)
    if url is None:  # no delayed reply possible: answer in this request
        return await answer()

    async def later() -> None:
        try:
            body = await answer()
            async with httpx.AsyncClient(timeout=10) as http:
                await http.post(url, json=body)
        except Exception:
            log.exception("ai answer failed")

    t = asyncio.create_task(later())
    _ASK_TASKS.add(t)
    t.add_done_callback(_ASK_TASKS.discard)
    return {"response_type": "ephemeral", "text": ":hourglass: Thinking (about 10-30 s)…"}


# ------------------------------------------------------------------ Jarvis (/jarvis)


async def _jarvis_status(st: AppState) -> str:
    hb = await st.bus.health("jarvis")
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    spent = await jarvis_engine.spent_today(st.pool)
    tasks = await st.pool.fetch(
        "SELECT id, status, title FROM jarvis_tasks ORDER BY id DESC LIMIT 3"
    )
    n = await st.pool.fetchval("SELECT count(*) FROM jarvis_tasks WHERE created_at >= $1", day)
    mem = {
        r["kind"]: r["n"]
        for r in await st.pool.fetch(
            "SELECT kind, count(*) AS n FROM jarvis_memory WHERE NOT retired GROUP BY kind"
        )
    }
    state = (hb or {}).get("state", "not running") if hb else "not running"
    lines = [
        f":robot_face: **Jarvis** is {state}: today {n} thoughts,"
        f" ${spent:.2f} of ${st.settings.jarvis_daily_usd:g}.",
        f"Memory: {mem.get('rule', 0)} rules, {mem.get('pattern', 0)} patterns,"
        f" {mem.get('mistake', 0)} mistakes.",
    ]
    lines += [f"- #{t['id']} {t['status']}: {t['title']}" for t in tasks]
    lines.append("Ask: `/jarvis <question>` · the app's Jarvis screen shows everything live.")
    return "\n".join(lines)


async def _jarvis_command(st: AppState, text: str, who: str) -> dict[str, Any]:
    if text.lower() in ("", "status", "help", "?"):
        return _private(await _jarvis_status(st))
    s = st.settings
    fact = jarvis_quick.match(text)
    if fact is not None:  # a plain fact: from the app's data, no AI (engine/jarvis/quick.py)
        try:
            ans = await jarvis_quick.answer(
                jarvis_tools.Ctx(pool=st.pool, bus=st.bus), fact, daily_usd=s.jarvis_daily_usd
            )
        except Exception:
            ans = None
        if ans is not None:
            tid = await jarvis_quick.record(
                st.pool, text=text[:2000], q=fact, answer_text=ans, by=f"mattermost:{who}"
            )
            await audit(
                st.pool, f"mattermost:{who}", "jarvis.ask", str(tid), details={"quick": fact.kind}
            )
            return {
                "response_type": "in_channel",
                "text": f":robot_face: **{who} asked Jarvis:** {text[:300]}\n{ans}"
                "\n_(from the app's data, no AI)_",
            }
    if not (claudecli.ai_on(s) and s.jarvis_enabled):
        return _private("Jarvis is off: put ANTHROPIC_API_KEY in the server's .env.")
    if await jarvis_engine.spent_today(st.pool) >= s.jarvis_daily_usd:
        return _private(f"Jarvis has used today's ${s.jarvis_daily_usd:g}; ask again tomorrow.")
    q = text[:2000]
    tid = await jarvis_engine.create_task(
        st.pool,
        origin="owner",
        trigger_kind="ask",
        title=f"You asked: {q[:200]}",
        prompt=f"The owner asks (from Mattermost):\n<question>\n{q}\n</question>",
        model=s.jarvis_ask_model or s.jarvis_deep_model,
        by=f"mattermost:{who}",
    )
    await audit(st.pool, f"mattermost:{who}", "jarvis.ask", str(tid), details={"question": q})
    return {
        "response_type": "in_channel",
        "text": f":robot_face: **{who} asked Jarvis:** {q}\n_On it (#{tid}). The answer is"
        " posted in the alerts channel in a minute or two, and shown live on the Jarvis screen._",
    }


# ------------------------------------------------------------------ buttons and dialog


async def _json(request: Request) -> dict[str, Any]:
    body = await request.body()
    if len(body) > 65536:
        return {}
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@router.post("/integrations/mattermost/action", include_in_schema=False)
async def action(request: Request, st: AppState = Depends(state)) -> JSONResponse:  # noqa: B008
    p = await _json(request)
    ctx = p.get("context") or {}
    data = verify(await action_key(st.bus), str(ctx.get("t", "")))
    if data is None:
        return JSONResponse({"ephemeral_text": "This button has expired or is not valid."})
    if not _user_ok(st, p):
        return JSONResponse({"ephemeral_text": "Not allowed: this account may not use it."})
    if not await _rate_ok(st, "action"):
        return JSONResponse({"ephemeral_text": "Too many requests, try again in a minute."})
    who = str(p.get("user_name") or p.get("user_id") or "unknown")
    if data["a"] == "skip":
        return JSONResponse(
            {"update": {"message": f"Setup `{data.get('id')}` skipped.", "props": {}}}
        )
    if data["a"] == "close":
        pct = int(data.get("percent", 100))
        r = await close_symbol(st, str(data["symbol"]), f"mattermost:{who}", pct)
        what = f"Close {pct}% {data['symbol']}" if pct != 100 else f"Close {data['symbol']}"
        return JSONResponse({"ephemeral_text": _result_text(r, what)})
    if data["a"] in ("breakeven", "cancel"):  # only reduce risk: no code
        return JSONResponse(await _reduce_action(st, data, who))
    if data["a"] == "deploy":
        return JSONResponse(await _open_deploy_dialog(st, data, p.get("trigger_id")))
    if data["a"] == "bot_set":
        return JSONResponse(await _open_bot_dialog(st, data, p.get("trigger_id")))
    if data["a"] != "place":
        return JSONResponse({"ephemeral_text": "Unknown action."})
    s = data["setup"]
    key = await action_key(st.bus)
    ttl = max(60, int(s.get("valid_until", 0) - time.time()))
    state_tok = sign(key, {"a": "confirm", "setup": s}, ttl)
    await st.bus.redis.set(f"{st.bus.prefix}mm:pending:{s['id']}", state_tok, ex=ttl)
    side = "LONG" if s["side"] == "buy" else "SHORT"
    size = (await LimitStore(st.pool).load(s["symbol"])).default_order_size
    dialog = {
        "callback_id": "place",
        "title": f"Confirm {side} {s['symbol']}"[:24],
        "introduction_text": (
            f"{side} **{size}** contracts {s['symbol']}, limit "
            f"**{s['entry']:,.1f}**, SL {s['stop_loss']:,.1f}, TP "
            f"{s['take_profit']:,.1f}. Real money: goes to Risk, then the "
            "exchange."
        ),
        "elements": [
            {
                "display_name": "Authenticator code",
                "name": "code",
                "type": "text",
                "subtype": "number",
                "min_length": 6,
                "max_length": 6,
            }
        ],
        "submit_label": "Place order",
        "state": state_tok,
    }
    try:
        async with httpx.AsyncClient(timeout=3) as http:
            resp = await http.post(
                f"{st.settings.mattermost_internal_url}/api/v4/actions/dialogs/open",
                json={
                    "trigger_id": p.get("trigger_id"),
                    "dialog": dialog,
                    "url": f"{st.settings.api_internal_url}/integrations/mattermost/dialog",
                },
            )
            resp.raise_for_status()
        return JSONResponse({})
    except Exception as e:  # fall back to the slash command
        log.warning("dialog open failed", extra={"error": type(e).__name__})
        return JSONResponse(
            {
                "ephemeral_text": f"Type `/entry confirm {s['id']} <code>` with "
                "your authenticator code to place it."
            }
        )


@router.post("/integrations/mattermost/dialog", include_in_schema=False)
async def dialog(request: Request, st: AppState = Depends(state)) -> JSONResponse:  # noqa: B008
    p = await _json(request)
    if p.get("cancelled"):
        return JSONResponse({})
    data = verify(await action_key(st.bus), str(p.get("state", "")))
    if data is not None and data.get("a") == "confirm_bot":
        code = str((p.get("submission") or {}).get("code", ""))
        why = await _check_code(st, code)
        if why:
            return JSONResponse({"errors": {"code": why}})
        await st.bus.redis.delete(f"{st.bus.prefix}mm:pending:bot")
        await _bot_apply(st, data["changes"], str(p.get("user_name") or p.get("user_id") or "?"))
        return JSONResponse({})
    if data is not None and data.get("a") == "confirm_deploy":
        code = str((p.get("submission") or {}).get("code", ""))
        who = str(p.get("user_name") or p.get("user_id") or "unknown")
        why = await _check_code(st, code)
        if why:
            return JSONResponse({"errors": {"code": why}})
        await st.bus.redis.delete(f"{st.bus.prefix}mm:pending:deploy")
        await _queue(st, data, who)
        return JSONResponse({})
    if data is None or data.get("a") != "confirm":
        return JSONResponse({"error": "This setup has expired: ask /entry again."})
    code = str((p.get("submission") or {}).get("code", ""))
    who = str(p.get("user_name") or p.get("user_id") or "unknown")
    why = await _check_code(st, code)
    if why:
        return JSONResponse({"errors": {"code": why}})
    await st.bus.redis.delete(f"{st.bus.prefix}mm:pending:{data['setup']['id']}")
    # the code was checked above; place without checking it twice (codes are single-use)
    r = await place_setup(st, data["setup"], f"mattermost:{who}")
    await _announce(st, data["setup"], r)
    return JSONResponse({})


async def _announce(st: AppState, setup: dict[str, Any], r: dict[str, Any]) -> None:
    side = "LONG" if setup["side"] == "buy" else "SHORT"
    text = _result_text(r, f"{side} {r.get('size', '')} {setup['symbol']} @ {setup['entry']:,.1f}")
    key = await action_key(st.bus)
    await st.bus.publish_json(
        ALERTS,
        "setup.order",
        {
            "severity": "important",
            "agent": f"setup.order:{setup['id']}",
            "title": f"Mattermost order: {side} {setup['symbol']}",
            "result": text,
            "stop_loss": setup["stop_loss"],
            "take_profit": setup["take_profit"],
            "mm_actions": [
                button(
                    f"Close {setup['symbol']} position",
                    _action_url(st),
                    sign(key, {"a": "close", "symbol": setup["symbol"]}, CLOSE_TTL_S),
                    "danger",
                )
            ],
        },
    )


# ------------------------------------------------------------------ /deploy


async def _deploy_command(st: AppState, args: list[str], who: str) -> dict[str, Any]:
    if args[:1] == ["confirm"]:
        if len(args) != 2:
            return _private("Use: /deploy confirm <code>")
        tok = await st.bus.redis.get(f"{st.bus.prefix}mm:pending:deploy")
        data = verify(
            await action_key(st.bus), tok.decode() if isinstance(tok, bytes) else str(tok or "")
        )
        if not data:
            return _private("Nothing to confirm: press Deploy latest again.")
        why = await _check_code(st, args[1])
        if why:
            return _private(f":no_entry: Not deployed: {why}.")
        await st.bus.redis.delete(f"{st.bus.prefix}mm:pending:deploy")
        return _private(await _queue(st, data, who))
    row = await st.pool.fetchrow("SELECT * FROM deploy_state WHERE id = 1")
    if row is None:
        return _private(
            "The server's deployer has never reported: it is not installed yet"
            " (SERVER_RUNBOOK §9, one-time: re-run infra/vps/provision.sh as root)."
        )
    from datetime import UTC, datetime

    alive = datetime.now(UTC) - row["checked_at"] < STALE
    ago_min = int((datetime.now(UTC) - row["checked_at"]).total_seconds() // 60)
    pending = jload(row["pending"]) or []
    recent = jload(row["recent"]) or []
    last = await st.pool.fetchrow(
        "SELECT kind, target, status, message, requested_at FROM deploy_requests"
        " ORDER BY id DESC LIMIT 1"
    )
    lines = [
        f"**Running:** `{row['head'][:7]}` {(recent[0]['subject'] if recent else '')}",
        f"**Deployer:** {'online' if alive else ':red_circle: offline'}"
        f" · last checked GitHub {ago_min} min ago",
    ]
    if row["fetch_error"]:
        # without this the card would say "latest commit" while it simply cannot see GitHub
        lines.append(
            ":warning: **Cannot read GitHub** (git fetch failed):"
            f" `{str(row['fetch_error'])[:200]}` · so new commits are not shown."
            " On the server: `bash scripts/server.sh deployer`."
        )
    if last:
        lines.append(
            f"**Last:** {last['kind']} `{last['target'][:7]}` · {last['status']}"
            f"{' · ' + last['message'] if last['message'] else ''}"
        )
    if pending:
        lines.append(f"**New commits ({len(pending)}):**")
        lines += [
            f"- `{c['sha'][:7]}` {c['subject']}"
            + (f" · CI {c.get('ci')}" if c.get("ci") not in (None, "unknown") else "")
            for c in pending[:6]
        ]
    elif not row["fetch_error"]:
        lines.append("The server runs the latest commit.")
    att: dict[str, Any] = {
        "color": "#3B82F6" if pending else "#2EA043",
        "title": ":package: Server version",
        "text": "\n".join(lines),
        "footer": "Deploy asks for your authenticator code. A failed deploy rolls back by itself.",
    }
    if pending and alive:
        key = await action_key(st.bus)
        url = _action_url(st)
        tgt = pending[0]["sha"]
        att["actions"] = [
            button(
                "Deploy latest",
                url,
                sign(key, {"a": "deploy", "target": tgt, "flat": False}, 900),
                "primary",
            ),
            button(
                "Deploy when flat",
                url,
                sign(key, {"a": "deploy", "target": tgt, "flat": True}, 900),
            ),
        ]
    return {"response_type": "ephemeral", "attachments": [att]}


async def _open_deploy_dialog(
    st: AppState, data: dict[str, Any], trigger_id: Any
) -> dict[str, Any]:
    key = await action_key(st.bus)
    state_tok = sign(
        key, {"a": "confirm_deploy", "target": data["target"], "flat": bool(data.get("flat"))}, 600
    )
    await st.bus.redis.set(f"{st.bus.prefix}mm:pending:deploy", state_tok, ex=600)
    dialog = {
        "callback_id": "deploy",
        "title": "Deploy to the server",
        "introduction_text": (
            f"Deploy `{data['target'][:7]}`"
            f"{' when you are flat' if data.get('flat') else ''}. The server"
            " rebuilds (1-3 min) and rolls back by itself if unhealthy."
        ),
        "elements": [
            {
                "display_name": "Authenticator code",
                "name": "code",
                "type": "text",
                "subtype": "number",
                "min_length": 6,
                "max_length": 6,
            }
        ],
        "submit_label": "Deploy",
        "state": state_tok,
    }
    try:
        async with httpx.AsyncClient(timeout=3) as http:
            resp = await http.post(
                f"{st.settings.mattermost_internal_url}/api/v4/actions/dialogs/open",
                json={
                    "trigger_id": trigger_id,
                    "dialog": dialog,
                    "url": f"{st.settings.api_internal_url}/integrations/mattermost/dialog",
                },
            )
            resp.raise_for_status()
        return {}
    except Exception as e:
        log.warning("dialog open failed", extra={"error": type(e).__name__})
        return {"ephemeral_text": "Type `/deploy confirm <code>` with your authenticator code."}


async def _queue(st: AppState, data: dict[str, Any], who: str) -> str:
    try:
        rid = await queue_deploy(
            st.pool,
            st.bus,
            "deploy",
            str(data["target"]),
            bool(data.get("flat")),
            f"mattermost:{who}",
        )
    except DeployRefused as e:
        return f":no_entry: Not deployed: {e.detail}."
    await audit(
        st.pool,
        f"mattermost:{who}",
        "deploy.deploy",
        str(data["target"]),
        details={"request": rid, "when_flat": bool(data.get("flat"))},
    )
    return (
        f":rocket: Deploy of `{str(data['target'])[:7]}` queued"
        f"{' (waits until you are flat)' if data.get('flat') else ''}: the result comes here."
    )


# ------------------------------------------------------------------ /bot


async def _bot_apply(st: AppState, changes: dict[str, Any], who: str) -> str:
    sets, vals = [], []
    for k in ("mode", "risk_usd", "max_trades_day"):
        if k in changes:
            vals.append(Decimal(str(changes[k])) if k == "risk_usd" else changes[k])
            sets.append(f"{k} = ${len(vals)}")
    vals.append(f"mattermost:{who}")
    await st.pool.execute(
        f"UPDATE bot_config SET {', '.join(sets)}, updated_by = ${len(vals)},"  # noqa: S608
        " updated_at = now() WHERE id = 1",
        *vals,
    )
    await audit(st.pool, f"mattermost:{who}", "bot.config", None, details=changes)
    text = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in changes.items())
    await st.bus.publish_json(
        ALERTS,
        "bot.config",
        {
            "severity": "critical" if changes.get("mode") == "live" else "important",
            "agent": "bot.config",
            "title": f"Bot changed: {text}",
            "by": f"mattermost:{who}",
        },
    )
    return f":robot_face: Bot: {text}."


def _usd(v: Any) -> str:
    d = Decimal(str(v or 0))
    return f"{'+' if d >= 0 else '-'}${abs(d):.2f}"


async def _bot_command(st: AppState, args: list[str], who: str) -> dict[str, Any]:
    bot = Bot(st.pool, st.bus)
    cfg = await bot.config()
    if args[:1] == ["confirm"]:
        if len(args) != 2:
            return _private("Use: /bot confirm <code>")
        tok = await st.bus.redis.get(f"{st.bus.prefix}mm:pending:bot")
        data = verify(
            await action_key(st.bus), tok.decode() if isinstance(tok, bytes) else str(tok or "")
        )
        if not data:
            return _private("Nothing to confirm: give the /bot command again.")
        why = await _check_code(st, args[1])
        if why:
            return _private(f":no_entry: Not changed: {why}.")
        await st.bus.redis.delete(f"{st.bus.prefix}mm:pending:bot")
        return _private(await _bot_apply(st, data["changes"], who))
    if args[:1] == ["report"]:  # auto-trading results table, now: day (default), week, month
        period = args[1] if len(args) > 1 else "day"
        if period not in ("day", "week", "month"):
            return _private("Use: /bot report · /bot report week · /bot report month")
        title, body, payload = await build_bot_report(
            st.pool, period, datetime.now(UTC), to_date=period == "month"
        )
        msg = alert_message("important", "bot.report", title, body, payload)
        return {"response_type": "in_channel", **msg}
    if args[:1] == ["week"]:  # the weekly performance report, now, for the last 7 days
        title, body, payload = await build_weekly(st.pool, datetime.now(UTC))
        msg = alert_message("important", "summary.weekly", title, body, payload)
        return {"response_type": "ephemeral", **msg}
    if args[:1] in (["off"], ["paper"]):  # less risk: at once
        return {"response_type": "in_channel", "text": await _bot_apply(st, {"mode": args[0]}, who)}
    changes: dict[str, Any] = {}
    if args[:1] == ["live"]:
        changes = {"mode": "live"}
    elif args[:1] in (["risk"], ["trades"]) and len(args) == 2:
        try:
            n = Decimal(args[1])
        except ArithmeticError:
            return _private("Use: /bot risk 5 or /bot trades 3")
        key = "risk_usd" if args[0] == "risk" else "max_trades_day"
        if n <= 0 if key == "risk_usd" else n < 0:
            return _private("Use a positive number.")
        changes = {key: str(n) if key == "risk_usd" else int(n)}  # JSON-safe
        if Decimal(str(changes[key])) <= Decimal(str(cfg[key])):  # lowering: at once
            return {"response_type": "in_channel", "text": await _bot_apply(st, changes, who)}
    elif args and args[0] not in ("status",):
        return _private(
            "Use: /bot · /bot off · /bot paper · /bot live"
            " · /bot risk 5 ($ risked per trade) · /bot trades 3 (live trades a day)"
            " · /bot report [week|month]"
            " · /bot week"
        )
    if changes:  # going live or raising a cap: the authenticator code first
        akey = await action_key(st.bus)
        tok = sign(akey, {"a": "confirm_bot", "changes": changes}, 600)
        await st.bus.redis.set(f"{st.bus.prefix}mm:pending:bot", tok, ex=600)
        text = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in changes.items())
        warn = (
            " **Real money:** the bot will place orders by itself (through Risk)."
            if changes.get("mode") == "live"
            else ""
        )
        return {
            "response_type": "ephemeral",
            "attachments": [
                {
                    "color": "#D93F3F" if changes.get("mode") == "live" else "#F0883E",
                    "title": f":robot_face: Change the bot: {text}?",
                    "text": f"Needs your authenticator code.{warn} Or type `/bot confirm <code>`.",
                    "actions": [
                        button(
                            "Confirm with code",
                            _action_url(st),
                            sign(akey, {"a": "bot_set", "changes": changes}, 600),
                            "danger",
                        )
                    ],
                }
            ],
        }
    s = await bot.status()
    mode = cfg["mode"]
    badge = {
        "off": ":white_circle: OFF",
        "paper": ":large_blue_circle: PAPER (no orders)",
        "live": ":red_circle: LIVE (real orders)",
    }[mode]
    lines = [
        f"**Mode:** {badge}",
        f"**Caps:** ${cfg['risk_usd']} risk per trade · {cfg['max_trades_day']} trades / day"
        + (
            f" · READY + limit entries (wait {cfg.get('limit_wait_min', 15)} min)"
            if cfg.get("limit_entries")
            else " · READY entries"
        )
        + " · one trade per symbol · Risk page daily loss",
    ]
    for m in ("paper", "live"):
        x = s[m]
        if x["closed"] or x["today"]:
            win = f"{x['wins'] * 100 // x['closed']}%" if x["closed"] else "—"
            lines.append(
                f"**{m.capitalize()}:** today {x['today']} trades, {_usd(x['today_pnl'])}"
                f" · all {x['closed']} closed, win {win}, {_usd(x['total_pnl'])}"
            )
    for t in s["open"]:
        waiting = t.get("entry_kind") == "limit" and t.get("filled_at") is None
        lines.append(
            f"- {'limit waiting' if waiting else 'open'} {t['mode']}:"
            f" {'LONG' if t['side'] == 'buy' else 'SHORT'}"
            f" {t['size']} {t['symbol']} @ {t['entry']} · SL {t['stop_loss']}"
            f" · TP {t['take_profit']}"
        )
    on = [
        r
        for r in await st.pool.fetch(
            "SELECT name, state FROM strategies WHERE NOT paused"
            " AND state IN ('paper', 'live_small', 'live') ORDER BY name"
        )
    ]
    from engine.strategies.registry import STRATEGY_NAMES as names

    lines.append(
        "**Other strategies on:** "
        + (
            ", ".join(
                f"{names.get(r['name'], r['name'])}"
                f" ({'PAPER' if r['state'] == 'paper' else 'LIVE'})"
                for r in on
            )
            or "none"
        )
    )
    beat = await st.bus.health("setups")
    lines.append(
        "**Bot engine:** "
        + (":large_green_circle: running" if beat else ":red_circle: not reporting")
    )
    lines.append(
        "_/bot off · /bot paper · /bot live · /bot risk 5 ($ risked per trade)"
        " · /bot trades 3 (live trades a day)_"
    )
    return {
        "response_type": "ephemeral",
        "attachments": [
            {
                "color": {"off": "#8B949E", "paper": "#3B82F6", "live": "#D93F3F"}[mode],
                "title": ":robot_face: Auto-trading bot",
                "text": "\n".join(lines),
            }
        ],
    }


async def _open_bot_dialog(st: AppState, data: dict[str, Any], trigger_id: Any) -> dict[str, Any]:
    key = await action_key(st.bus)
    state_tok = sign(key, {"a": "confirm_bot", "changes": data["changes"]}, 600)
    await st.bus.redis.set(f"{st.bus.prefix}mm:pending:bot", state_tok, ex=600)
    text = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in data["changes"].items())
    dialog = {
        "callback_id": "bot",
        "title": "Change the bot",
        "introduction_text": f"Set the bot: {text}.",
        "elements": [
            {
                "display_name": "Authenticator code",
                "name": "code",
                "type": "text",
                "subtype": "number",
                "min_length": 6,
                "max_length": 6,
            }
        ],
        "submit_label": "Confirm",
        "state": state_tok,
    }
    try:
        async with httpx.AsyncClient(timeout=3) as http:
            resp = await http.post(
                f"{st.settings.mattermost_internal_url}/api/v4/actions/dialogs/open",
                json={
                    "trigger_id": trigger_id,
                    "dialog": dialog,
                    "url": f"{st.settings.api_internal_url}/integrations/mattermost/dialog",
                },
            )
            resp.raise_for_status()
        return {}
    except Exception as e:
        log.warning("dialog open failed", extra={"error": type(e).__name__})
        return {"ephemeral_text": "Type `/bot confirm <code>` with your authenticator code."}


def breakeven_stop(entry: Decimal, long: bool, tick: Decimal | None) -> Decimal:
    """The entry on the exchange's tick grid, rounded toward the winning side (a long's stop
    up, a short's down), so the stop never sits on the losing side of the entry."""
    if not tick or tick <= 0:
        return entry
    steps = entry / tick
    n = steps.to_integral_value(rounding="ROUND_CEILING" if long else "ROUND_FLOOR")
    return (n * tick).quantize(tick)


async def _breakeven_plan(st: AppState, sym: str) -> tuple[int, Decimal] | str:
    """Checked when the button is pressed, not when the alert was sent: the open position,
    its stop-loss order now (an edited stop has a new id) and the mark. The reason in plain
    words when the stop cannot move to the entry."""
    pos = await st.pool.fetchrow(
        "SELECT p.size, p.entry_price, pr.tick_size FROM positions p"
        " LEFT JOIN products pr ON pr.symbol = p.symbol WHERE p.symbol = $1 AND p.size <> 0",
        sym,
    )
    if pos is None or not pos["entry_price"]:
        return "no open position (it was closed)."
    long = pos["size"] > 0
    sl = await st.pool.fetchrow(
        "SELECT id, stop_price FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
        " AND stop_order_type = 'stop_loss_order' ORDER BY id DESC LIMIT 1",
        sym,
    )
    if sl is None:
        return "there is no stop-loss order open to move."
    tick = Decimal(pos["tick_size"]) if pos["tick_size"] else None
    stop = breakeven_stop(Decimal(pos["entry_price"]), long, tick)
    cur = Decimal(sl["stop_price"]) if sl["stop_price"] is not None else None
    if cur is not None and (cur >= stop if long else cur <= stop):
        return f"the stop is already at or past the entry ({cur:,.1f})."
    mark = await latest_mark(st.pool, sym, datetime.now(UTC))
    if mark is not None and (mark.price <= stop if long else mark.price >= stop):
        return (
            f"price ({mark.price:,.1f}) is back at or past your entry ({stop:,.1f}): a stop there"
            " would trigger at once, so the exchange refuses it. Try again once the trade is"
            " in profit."
        )
    return int(sl["id"]), stop


async def _reduce_action(st: AppState, data: dict[str, Any], who: str) -> dict[str, Any]:
    """Monitor buttons: stop-loss to breakeven, cancel a resting order (through Risk)."""
    sym = str(data["symbol"])
    oid = int(data["order_id"])
    slot = int(time.time()) // 30
    if data["a"] == "breakeven":
        what = f"{sym} stop-loss to breakeven"
        plan = await _breakeven_plan(st, sym)
        if isinstance(plan, str):
            return {"ephemeral_text": f":information_source: {what}: {plan}"}
        oid, stop = plan
        intent = OrderIntent.create(
            "mattermost",
            Action.MODIFY,
            sym,
            idempotency_key=f"mm:be:{oid}:{slot}",
            order_id=oid,
            stop_price=stop,
        )
    else:
        intent = OrderIntent.create(
            "mattermost", Action.CANCEL, sym, idempotency_key=f"mm:cancel:{oid}", order_id=oid
        )
        what = f"Cancel order {oid}"
    rec, created = await submit_intent(st.pool, st.bus, intent, actor=f"mattermost:{who}")
    if created:
        await audit(
            st.pool,
            f"mattermost:{who}",
            f"mattermost.{data['a']}",
            str(intent.id),
            details={"symbol": sym, "order_id": oid},
        )
    r = await _wait_final(st, rec.intent.id)
    return {"ephemeral_text": _result_text(r, what)}
