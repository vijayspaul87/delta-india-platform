"""Inbound webhooks: TradingView alerts become order intents (Risk -> Execution).

TradingView cannot send custom headers or sign its requests, so a webhook is authenticated by:
- the source IP (TradingView's published addresses, `WEBHOOK_ALLOWED_IPS`),
- an unguessable id in the URL, and
- a secret inside the alert message (stored here only as a SHA-256 hash).

What a webhook may do is limited when it is created (with step-up): a symbol allowlist and a
maximum size per order. Its orders cannot answer a step-up prompt, so those limits stand in
for it. Every order still goes through the Risk agent (limits, kill switch) and the
Execution agent; the API never calls Delta. TradingView cancels a request after 3 s, so the
receiver only queues the intent and answers 202; the outcome arrives as usual (alerts,
History, Orders).

Management (/webhooks...) needs a session like every other page and is never exposed
without Cloudflare Access; only /inbound/... is reachable by TradingView.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from api.deps import AppState, Ctx, client_ip, ctx, jload, state
from api.routes.market import get_product
from engine.common import jsonx
from engine.common.trading.audit import audit
from engine.common.trading.brackets import bracket_prices, load_preset
from engine.common.trading.limits import LimitStore
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.state import latest_mark
from engine.common.trading.streams import ALERTS, submit_intent

router = APIRouter(tags=["webhooks"])

MAX_BODY = 4096
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
FAIL_LIMIT = 20  # refused deliveries per IP per 10 min before we stop recording them
INBOUND_PATH = "/inbound/tradingview/"
TARGET_ACTIONS = ("long", "short", "exit_long", "exit_short")
EXAMPLE_ID = "{{strategy.order.id}}-{{timenow}}"


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def hook_url(st: AppState, hook_id: str) -> str:
    return f"{st.settings.api_origin.rstrip('/')}{INBOUND_PATH}{hook_id}"


def example_message(secret: str, symbol: str) -> dict[str, Any]:
    return {
        "secret": secret,
        "symbol": symbol,
        "action": "{{strategy.order.action}}",
        "size": 1,
        "type": "market",
        "id": EXAMPLE_ID,
    }


def ip_allowed(ip: str, allowed: str) -> bool:
    if allowed.strip().lower() == "any":
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for item in allowed.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            if addr in ipaddress.ip_network(item, strict=False):
                return True
        except ValueError:
            continue
    return False


# ------------------------------------------------------------------ message


class TVMessage(BaseModel):
    """The alert message TradingView posts (JSON). Unknown fields are refused, so a typo such
    as "qty" fails loudly instead of being ignored."""

    model_config = ConfigDict(extra="forbid")

    secret: str = Field(min_length=1, max_length=200)
    symbol: str = Field(min_length=1, max_length=40)
    # buy/sell/close/cancel: one order each. long/short: "be long/short `size`" (the app
    # works out the order from the position; repeats do nothing). exit_long/exit_short: close
    # only a position on that side. ping: delivery test, trades nothing.
    action: Literal[
        "buy", "sell", "close", "cancel", "long", "short", "exit_long", "exit_short", "ping"
    ]
    size: int | None = Field(default=None, gt=0)  # Delta contracts (not TradingView units)
    type: Literal["market", "limit"] = "market"
    price: Decimal | None = Field(default=None, gt=0)
    reduce_only: bool = False
    stop_loss: Decimal | None = Field(default=None, gt=0)
    take_profit: Decimal | None = Field(default=None, gt=0)
    percent: Decimal | None = Field(default=None, gt=0, le=100)  # close only
    id: str | None = Field(default=None, max_length=200)  # dedupe key

    @field_validator("action", "type", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("symbol", mode="before")
    @classmethod
    def _upper(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v

    def intent_args(self) -> tuple[Action, dict[str, Any]]:
        if self.action in ("buy", "sell"):
            if self.size is None:
                raise ValueError("size is required for buy and sell")
            if self.type == "limit" and self.price is None:
                raise ValueError("price is required for a limit order")
            if self.type == "market" and self.price is not None:
                raise ValueError("price is only for limit orders")
            return Action.PLACE, {
                "side": self.action,
                "size": self.size,
                "kind": self.type,
                "limit_price": self.price,
                "reduce_only": self.reduce_only,
                "bracket_stop_loss_price": self.stop_loss,
                "bracket_take_profit_price": self.take_profit,
            }
        if self.action == "close":
            return Action.CLOSE_POSITION, {"percent": self.percent or Decimal(100)}
        return Action.CANCEL_ALL, {}


# ------------------------------------------------------------------ auto bracket


async def _auto_bracket(st: AppState, symbol: str, params: dict[str, Any]) -> dict[str, Any]:
    """An entry without its own stop-loss / take-profit gets them from the owner's defaults
    (Risk page: default stop %, risk:reward), priced from the limit price or the latest mark.
    A stop given in the alert is kept and sets the distance for the take-profit."""
    if params.get("reduce_only"):
        return params
    sl = params.get("bracket_stop_loss_price")
    tp = params.get("bracket_take_profit_price")
    if sl and tp:
        return params
    lim = await LimitStore(st.pool).load(symbol)
    if not lim.auto_bracket_alerts:
        return params
    entry = params.get("limit_price")
    if entry is None:
        mark = await latest_mark(st.pool, symbol, datetime.now(UTC))
        if mark is None:
            return params  # no price to work from; Risk refuses it if a stop is required
        entry = mark.price
    try:
        tick = st.products.by_symbol(symbol).tick_size
    except Exception:
        tick = None
    new_sl, new_tp = bracket_prices(
        str(params["side"]),
        Decimal(str(entry)),
        stop_pct=lim.default_stop_pct,
        reward_risk=lim.reward_risk,
        tick=tick,
        stop=Decimal(str(sl)) if sl else None,
        preset=await load_preset(st.pool, symbol),
    )
    return {
        **params,
        "bracket_stop_loss_price": sl or new_sl,
        "bracket_take_profit_price": tp or new_tp,
    }


def _bracket_note(params: dict[str, Any]) -> str:
    sl, tp = params.get("bracket_stop_loss_price"), params.get("bracket_take_profit_price")
    return f" (SL {sl}, TP {tp})" if sl or tp else ""


# ------------------------------------------------------------------ receiver


async def _count(st: AppState, key: str, ttl: int) -> int:
    k = st.bus.prefix + key
    n = int(await st.bus.redis.incr(k))
    if n == 1:
        await st.bus.redis.expire(k, ttl)
    return n


async def _record(
    st: AppState,
    hook_id: str | None,
    ip: str,
    accepted: bool,
    reason: str | None,
    payload: Any,
    intent_id: uuid.UUID | None = None,
) -> None:
    await st.pool.execute(
        "INSERT INTO webhook_deliveries (webhook_id, ip, accepted, reason, intent_id, payload)"
        " VALUES ($1, $2, $3, $4, $5, $6::jsonb)",
        hook_id,
        ip,
        accepted,
        reason,
        intent_id,
        None if payload is None else jsonx.dumps(payload).decode(),
    )


def _redact(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: ("***" if k == "secret" else v) for k, v in data.items()}
    return {"text": "(body not kept: not a JSON object)"}


async def _refuse(
    st: AppState,
    *,
    status: int,
    error: str,
    ip: str,
    hook: dict[str, Any] | None = None,
    detail: str | None = None,
    payload: Any = None,
    alert: str | None = None,
) -> JSONResponse:
    """Answer a refused delivery. Recorded (up to FAIL_LIMIT per IP per 10 min) and, when
    the sender is a known webhook, alerted: a TradingView alert that did not trade is
    something the owner must hear about."""
    bucket = int(time.time() // 600)
    if await _count(st, f"wh:fail:{ip}:{bucket}", 1200) <= FAIL_LIMIT:
        await _record(
            st,
            hook["id"] if hook else None,
            ip,
            False,
            f"{error}: {detail}" if detail else error,
            None if payload is None else _redact(payload),
        )
        if hook is not None and alert:
            await st.bus.publish_json(
                ALERTS,
                "webhook.refused",
                {
                    "severity": "important",
                    "title": f"Webhook {hook['name']}: {alert}",
                    "webhook": hook["name"],
                    "error": error,
                    "detail": detail,
                    "ip": ip,
                },
            )
    body: dict[str, Any] = {"error": error}
    if detail and hook is not None:  # only an authenticated sender learns why
        body["detail"] = detail
    return JSONResponse(body, status_code=status)


async def projected_position(st: AppState, symbol: str) -> int:
    """Where the position in `symbol` is heading: the position now, plus open orders that are
    not reduce-only, plus place intents still on their way through Risk/Execution (two alerts
    a second apart must not both see "flat")."""
    pos = await st.pool.fetchval(
        "SELECT COALESCE(sum(size), 0) FROM positions WHERE symbol = $1", symbol
    )
    resting = await st.pool.fetchval(
        "SELECT COALESCE(sum(CASE WHEN side = 'buy' THEN unfilled_size ELSE -unfilled_size END),"
        " 0) FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
        " AND NOT COALESCE(reduce_only, false)",
        symbol,
    )
    flying = await st.pool.fetchval(
        "SELECT COALESCE(sum(CASE WHEN params->>'side' = 'buy' THEN (params->>'size')::int"
        " ELSE -(params->>'size')::int END), 0) FROM order_intents WHERE symbol = $1"
        " AND action = 'place' AND status IN ('pending_risk', 'approved', 'submitting')"
        " AND COALESCE((params->>'reduce_only')::boolean, false) = false"
        " AND created_at > now() - interval '10 minutes'",
        symbol,
    )
    return int(pos or 0) + int(resting or 0) + int(flying or 0)


async def _entry_guards(
    st: AppState, hook: dict[str, Any], msg: TVMessage
) -> tuple[str, str] | None:
    """Refuse a buy/sell that would take the position past the webhook's cap, or that comes
    within its cooldown of the last accepted entry. Closes and cancels are never blocked."""
    side = 1 if msg.action == "buy" else -1
    size = msg.size or 0
    cap = hook.get("max_position") or hook["max_size"]
    now = await projected_position(st, msg.symbol)
    after = now + side * size
    if abs(after) > cap and abs(after) > abs(now):
        return "position_limit", f"position would be {after} (now {now}), max {cap}"
    cooldown = int(hook.get("cooldown_s") or 0)
    if cooldown > 0:
        # atomic: of two alerts arriving together, only one gets the slot
        k = f"{st.bus.prefix}wh:cool:{hook['id']}"
        if not await st.bus.redis.set(k, "1", nx=True, ex=cooldown):
            ttl = await st.bus.redis.ttl(k)
            return "cooldown", f"another entry was accepted less than {cooldown}s ago ({ttl}s left)"
    return None


async def _target(
    st: AppState,
    hook: dict[str, Any],
    msg: TVMessage,
    key: str,
    origin: str,
    ip: str,
    data: dict[str, Any],
) -> Any:
    """long/short/exit_*: compare the wanted position with where the position is heading
    and send only what is missing. A reversal is a close followed by the new entry; an alert
    repeated while the position is already there does nothing."""
    keys = [key, f"{key}:close"]
    done = await st.pool.fetch(
        "SELECT id FROM order_intents WHERE idempotency_key = ANY($1::text[])", keys
    )
    if done:
        await _record(st, hook["id"], ip, True, "replay", _redact(data), done[0]["id"])
        return {"accepted": True, "replayed": True}
    now = await projected_position(st, msg.symbol)
    want_side = 1 if msg.action in ("long", "exit_long") else -1
    plan: list[tuple[Action, dict[str, Any], str]] = []  # (action, params, key)
    if msg.action in ("exit_long", "exit_short"):
        if now * want_side > 0:
            plan.append((Action.CLOSE_POSITION, {"percent": Decimal(100)}, keys[1]))
        note = "closing" if plan else f"nothing to do: not {'long' if want_side == 1 else 'short'}"
    else:
        target = want_side * int(msg.size or 0)
        cap = hook.get("max_position") or hook["max_size"]
        if abs(target) > cap:
            return await _refuse(
                st, status=409, error="position_limit", ip=ip, hook=hook, payload=data,
                detail=f"wanted position {target} > max {cap}", alert="position limit reached",
            )  # fmt: skip
        if now * want_side < 0:  # on the other side: close it first
            plan.append((Action.CLOSE_POSITION, {"percent": Decimal(100)}, keys[1]))
            now = 0
        missing = abs(target) - abs(now) if now * want_side >= 0 else abs(target)
        if missing > 0:
            if missing > hook["max_size"]:
                return await _refuse(
                    st, status=422, error="size_above_max", ip=ip, hook=hook, payload=data,
                    detail=f"order {missing} > max size {hook['max_size']}",
                    alert="size above the webhook's maximum",
                )  # fmt: skip
            cooldown = int(hook.get("cooldown_s") or 0)
            if cooldown > 0:
                k = f"{st.bus.prefix}wh:cool:{hook['id']}"
                if not await st.bus.redis.set(k, "1", nx=True, ex=cooldown):
                    return await _refuse(
                        st, status=409, error="cooldown", ip=ip, hook=hook, payload=data,
                        detail=f"another entry was accepted less than {cooldown}s ago",
                        alert="cooldown",
                    )  # fmt: skip
            side = "buy" if want_side == 1 else "sell"
            entry = await _auto_bracket(
                st, msg.symbol, {"side": side, "size": missing, "kind": "market"}
            )
            plan.append((Action.PLACE, entry, keys[0]))
        note = (
            " then ".join(
                "close"
                if a == Action.CLOSE_POSITION
                else f"{p['side']} {p['size']}{_bracket_note(p)}"
                for a, p, _ in plan
            )
            or f"nothing to do: already {msg.action} {abs(now)}"
        )
    last_id = None
    for action, params, k in plan:
        intent = OrderIntent.create(origin, action, msg.symbol, idempotency_key=k, **params)
        rec, created = await submit_intent(st.pool, st.bus, intent, actor=origin)
        last_id = rec.intent.id
        if created:
            await audit(
                st.pool, origin, f"webhook.{action.value}", str(intent.id),
                details={"ip": ip, "webhook": hook["id"], "symbol": msg.symbol,
                         "params": rec.intent.params, "wanted": msg.action},
            )  # fmt: skip
    await st.pool.execute("UPDATE webhooks SET last_used_at = now() WHERE id = $1", hook["id"])
    await _record(st, hook["id"], ip, True, note, _redact(data), last_id)
    return {"accepted": True, "plan": note, "intent_id": str(last_id) if last_id else None}


@router.post(INBOUND_PATH + "{hook_id}", status_code=202)
async def tradingview(
    hook_id: str,
    request: Request,
    st: AppState = Depends(state),  # noqa: B008
) -> Any:
    ip = client_ip(request, st.settings)
    if not ip_allowed(ip, st.settings.webhook_allowed_ips):
        return await _refuse(st, status=403, error="forbidden", ip=ip, detail="source IP")
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_BODY):
        return await _refuse(st, status=413, error="too_large", ip=ip)
    raw = await request.body()
    if len(raw) > MAX_BODY:
        return await _refuse(st, status=413, error="too_large", ip=ip)
    try:
        data = jsonx.loads(raw)
    except jsonx.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        # not stored: a broken alert body usually still carries the hook's secret in clear
        return await _refuse(st, status=400, error="not_json", ip=ip, payload=None)

    row = await st.pool.fetchrow("SELECT * FROM webhooks WHERE id = $1", hook_id[:64])
    sent = data.get("secret")
    if (
        row is None
        or not isinstance(sent, str)
        or not hmac.compare_digest(_hash(sent), row["secret_hash"])
    ):
        if row is not None:  # a known URL with a wrong secret: tell the owner
            hook = dict(row)
            return await _refuse(
                st,
                status=401,
                error="unauthorized",
                ip=ip,
                hook=hook,
                payload=data,
                alert="wrong secret",
            )
        return await _refuse(st, status=401, error="unauthorized", ip=ip)
    hook = dict(row)
    if not hook["enabled"]:
        return await _refuse(
            st, status=403, error="disabled", ip=ip, hook=hook, payload=data, detail="disabled"
        )

    try:
        msg = TVMessage.model_validate(data)
        if msg.action in TARGET_ACTIONS and msg.action in ("long", "short") and not msg.size:
            raise ValueError("size is required for long and short (the position to hold)")
        action, params = (
            msg.intent_args()
            if msg.action not in ("ping", *TARGET_ACTIONS)
            else (Action.CANCEL_ALL, {})
        )
    except (ValidationError, ValueError) as e:
        detail = (
            "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
            if isinstance(e, ValidationError)
            else str(e)
        )
        return await _refuse(
            st,
            status=422,
            error="invalid_message",
            ip=ip,
            hook=hook,
            payload=data,
            detail=detail[:500],
            alert="message refused",
        )
    if msg.symbol not in hook["symbols"]:
        return await _refuse(
            st,
            status=422,
            error="symbol_not_allowed",
            ip=ip,
            hook=hook,
            payload=data,
            detail=f"{msg.symbol} is not in this webhook's symbols",
            alert="symbol not allowed",
        )
    if msg.action == "ping":
        # a delivery test: authenticated and logged like an order, but nothing is traded
        await st.pool.execute("UPDATE webhooks SET last_used_at = now() WHERE id = $1", hook["id"])
        await _record(st, hook["id"], ip, True, "ping: test only, nothing traded", _redact(data))
        return {"accepted": True, "ping": True}
    if msg.size is not None and msg.size > hook["max_size"] and msg.action not in TARGET_ACTIONS:
        return await _refuse(
            st,
            status=422,
            error="size_above_max",
            ip=ip,
            hook=hook,
            payload=data,
            detail=f"size {msg.size} > max {hook['max_size']}",
            alert="size above the webhook's maximum",
        )
    minute = int(time.time() // 60)
    if await _count(st, f"wh:rate:{hook['id']}:{minute}", 120) > st.settings.webhook_rate_per_min:
        return await _refuse(
            st,
            status=429,
            error="rate_limited",
            ip=ip,
            hook=hook,
            payload=data,
            detail=f"max {st.settings.webhook_rate_per_min} per minute",
            alert="rate limited",
        )

    # The same alert delivered twice must make one order: dedupe on the message's id, or on
    # the exact message within the same minute when it has none.
    basis = msg.id if msg.id else f"{hashlib.sha256(raw).hexdigest()}:{minute}"
    key = f"webhook:{hook['id']}:{hashlib.sha256(basis.encode()).hexdigest()[:40]}"
    origin = f"webhook:{hook['name']}"
    if msg.action in TARGET_ACTIONS:
        return await _target(st, hook, msg, key, origin, ip, data)
    replay = await st.pool.fetchval("SELECT 1 FROM order_intents WHERE idempotency_key = $1", key)
    if not replay and action == Action.PLACE and not msg.reduce_only:
        refusal = await _entry_guards(st, hook, msg)
        if refusal is not None:
            error, detail = refusal
            return await _refuse(
                st,
                status=409,
                error=error,
                ip=ip,
                hook=hook,
                payload=data,
                detail=detail,
                alert="cooldown" if error == "cooldown" else "position limit reached",
            )
    if not replay and action == Action.PLACE:
        params = await _auto_bracket(st, msg.symbol, params)
    try:
        intent = OrderIntent.create(origin, action, msg.symbol, idempotency_key=key, **params)
    except ValueError as e:
        return await _refuse(
            st,
            status=422,
            error="invalid_order",
            ip=ip,
            hook=hook,
            payload=data,
            detail=str(e)[:500],
            alert="order refused",
        )
    rec, created = await submit_intent(st.pool, st.bus, intent, actor=origin)
    if created:
        await audit(
            st.pool,
            origin,
            f"webhook.{action.value}",
            str(intent.id),
            details={
                "ip": ip,
                "webhook": hook["id"],
                "symbol": msg.symbol,
                "params": rec.intent.params,
            },
        )
    await st.pool.execute("UPDATE webhooks SET last_used_at = now() WHERE id = $1", hook["id"])
    await _record(
        st, hook["id"], ip, True, None if created else "replay", _redact(data), rec.intent.id
    )
    return {"accepted": True, "intent_id": str(rec.intent.id), "replayed": not created}


# ------------------------------------------------------------------ management


class CreateBody(BaseModel):
    name: str
    symbols: list[str] = Field(min_length=1, max_length=20)
    max_size: int = Field(gt=0, le=1_000_000)
    max_position: int | None = Field(default=None, gt=0, le=1_000_000)  # default: max_size
    cooldown_s: int = Field(default=60, ge=0, le=86_400)


class PatchBody(BaseModel):
    enabled: bool | None = None
    symbols: list[str] | None = Field(default=None, min_length=1, max_length=20)
    max_size: int | None = Field(default=None, gt=0, le=1_000_000)
    max_position: int | None = Field(default=None, gt=0, le=1_000_000)
    cooldown_s: int | None = Field(default=None, ge=0, le=86_400)


def _view(st: AppState, r: Any) -> dict[str, Any]:
    d = dict(r)
    d.pop("secret_hash", None)
    d.pop("user_id", None)
    return d | {"url": hook_url(st, d["id"])}


async def _symbols(c: Ctx, symbols: list[str]) -> list[str]:
    out: list[str] = []
    for s in symbols:
        s = s.strip().upper()
        await get_product(c, s)  # 422 unknown_symbol
        if s not in out:
            out.append(s)
    return out


async def _own(c: Ctx, hook_id: str) -> dict[str, Any]:
    row = await c.st.pool.fetchrow(
        "SELECT * FROM webhooks WHERE id = $1 AND user_id = $2", hook_id, c.session.user.id
    )
    if row is None:
        raise HTTPException(404, {"error": "unknown_webhook"})
    return dict(row)


async def _alert(c: Ctx, what: str, name: str) -> None:
    await c.st.bus.publish_json(
        ALERTS,
        f"webhook.{what}",
        {
            "severity": "important",
            "title": f"Webhook {name} {what}",
            "user": c.session.user.username,
            "ip": c.ip,
        },
    )


@router.get("/webhooks")
async def list_hooks(c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    rows = await c.st.pool.fetch(
        "SELECT * FROM webhooks WHERE user_id = $1 ORDER BY created_at", c.session.user.id
    )
    return {
        "webhooks": [_view(c.st, r) for r in rows],
        "allowed_ips": c.st.settings.webhook_allowed_ips,
        "rate_per_min": c.st.settings.webhook_rate_per_min,
        "public": not c.st.settings.api_origin.startswith(("http://localhost", "http://127.")),
    }


@router.post("/webhooks", status_code=201)
async def create_hook(body: CreateBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("creating a webhook")
    name = body.name.strip().lower()
    if not NAME_RE.match(name):
        raise HTTPException(
            422, {"error": "invalid_name", "detail": "a-z, 0-9, - and _, up to 40 characters"}
        )
    symbols = await _symbols(c, body.symbols)
    hook_id = secrets.token_urlsafe(18)
    secret = secrets.token_urlsafe(24)
    try:
        row = await c.st.pool.fetchrow(
            "INSERT INTO webhooks (id, user_id, name, secret_hash, symbols, max_size,"
            " max_position, cooldown_s) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING *",
            hook_id,
            c.session.user.id,
            name,
            _hash(secret),
            symbols,
            body.max_size,
            body.max_position or body.max_size,
            body.cooldown_s,
        )
    except Exception as e:  # unique name
        if "unique" in str(e).lower():
            raise HTTPException(409, {"error": "name_taken"}) from None
        raise
    await c.audit("webhook.created", hook_id, name=name, symbols=symbols, max_size=body.max_size)
    await _alert(c, "created", name)
    return _view(c.st, row) | {
        "secret": secret,
        "message_example": example_message(secret, symbols[0]),
    }


@router.patch("/webhooks/{hook_id}")
async def patch_hook(
    hook_id: str,
    body: PatchBody,
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    hook = await _own(c, hook_id)
    only_disable = (
        body.enabled is False
        and body.symbols is None
        and body.max_size is None
        and body.max_position is None
        and body.cooldown_s is None
    )
    if not only_disable:  # turning off needs no step-up (like the kill switch)
        c.require_stepup("changing a webhook")
    symbols = await _symbols(c, body.symbols) if body.symbols is not None else hook["symbols"]
    row = await c.st.pool.fetchrow(
        "UPDATE webhooks SET enabled = $2, symbols = $3, max_size = $4, max_position = $5,"
        " cooldown_s = $6 WHERE id = $1 RETURNING *",
        hook_id,
        hook["enabled"] if body.enabled is None else body.enabled,
        symbols,
        body.max_size or hook["max_size"],
        body.max_position or hook["max_position"] or hook["max_size"],
        hook["cooldown_s"] if body.cooldown_s is None else body.cooldown_s,
    )
    keys = ("enabled", "symbols", "max_size", "max_position", "cooldown_s")
    before = {k: hook[k] for k in keys}
    after = {k: row[k] for k in keys}
    await c.audit("webhook.changed", hook_id, name=hook["name"], before=before, after=after)
    await _alert(c, "disabled" if only_disable else "changed", hook["name"])
    return _view(c.st, row)


@router.post("/webhooks/{hook_id}/rotate")
async def rotate_hook(hook_id: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    c.require_stepup("changing a webhook secret")
    hook = await _own(c, hook_id)
    secret = secrets.token_urlsafe(24)
    row = await c.st.pool.fetchrow(
        "UPDATE webhooks SET secret_hash = $2 WHERE id = $1 RETURNING *", hook_id, _hash(secret)
    )
    await c.audit("webhook.secret_rotated", hook_id, name=hook["name"])
    await _alert(c, "secret changed", hook["name"])
    return _view(c.st, row) | {
        "secret": secret,
        "message_example": example_message(secret, hook["symbols"][0]),
    }


@router.delete("/webhooks/{hook_id}")
async def delete_hook(hook_id: str, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    """Removing access needs no step-up."""
    hook = await _own(c, hook_id)
    await c.st.pool.execute("DELETE FROM webhooks WHERE id = $1", hook_id)
    await c.audit("webhook.deleted", hook_id, name=hook["name"])
    await _alert(c, "deleted", hook["name"])
    return {"deleted": True}


@router.get("/webhooks/{hook_id}/deliveries")
async def deliveries(
    hook_id: str,
    limit: int = Query(50, ge=1, le=500),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    await _own(c, hook_id)
    rows = await c.st.pool.fetch(
        "SELECT d.id, d.received_at, d.ip, d.accepted, d.reason, d.intent_id, d.payload,"
        " i.status AS intent_status, i.reject_reason"
        " FROM webhook_deliveries d LEFT JOIN order_intents i ON i.id = d.intent_id"
        " WHERE d.webhook_id = $1 ORDER BY d.received_at DESC LIMIT $2",
        hook_id,
        limit,
    )
    return [dict(r) | {"payload": jload(r["payload"])} for r in rows]
