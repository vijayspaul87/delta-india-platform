"""Trade journal: every trade (from opening to flat) explained, plus the owner's notes.

Read-only over the trading tables; the only write is the owner's note on a trade.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import Ctx, ctx, jload
from api.routes.market import dec
from engine.common.trading.journal import (
    Trade,
    _p,
    _usd,
    cause,
    duration,
    est_fees,
    excursions,
    group_trades,
    observations,
    pnl,
)

router = APIRouter(tags=["journal"])
LOOKBACK = timedelta(days=180)
MAX_FILLS = 5000
MAX_BARS = 20_000


class NoteBody(BaseModel):
    note: str = Field("", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=12)
    rating: int | None = Field(None, ge=1, le=5)


async def _products(c: Ctx) -> dict[str, dict[str, Any]]:
    out = {}
    for r in await c.st.pool.fetch("SELECT symbol, contract_value, tick_size, raw FROM products"):
        raw = jload(r["raw"]) or {}
        out[r["symbol"]] = {
            "cv": r["contract_value"] or Decimal(1),
            "tick": r["tick_size"],
            "inverse": raw.get("notional_type") == "inverse",
            "maker": dec(raw.get("maker_commission_rate")) or Decimal(0),
            "taker": dec(raw.get("taker_commission_rate")) or Decimal(0),
            "default_leverage": dec(raw.get("default_leverage")),
            "unit": raw.get("contract_unit_currency") or "",
        }
    return out


async def _leverage_at(c: Ctx, symbol: str, ts: datetime, default: Decimal | None) -> Decimal:
    v = await c.st.pool.fetchval(
        "SELECT params->>'leverage' FROM order_intents WHERE action = 'set_leverage'"
        " AND symbol = $1 AND status = 'done' AND updated_at <= $2"
        " ORDER BY updated_at DESC LIMIT 1",
        symbol,
        ts,
    )
    return Decimal(v) if v is not None else (default or Decimal(1))


async def _context(c: Ctx, trades: list[Trade]) -> dict[str, Any]:
    """Orders, intents, webhook deliveries and notes for the fills of these trades."""
    pool = c.st.pool
    order_ids = {g.fill["order_id"] for t in trades for g in t.legs if g.fill["order_id"]}
    coids = {
        g.fill["client_order_id"] for t in trades for g in t.legs if g.fill.get("client_order_id")
    }
    orders = {
        r["id"]: dict(r)
        for r in await pool.fetch(
            "SELECT id, client_order_id, intent_id, origin, order_type, stop_order_type,"
            " limit_price, stop_price, average_fill_price, reduce_only, bracket_order,"
            " created_at, raw FROM orders WHERE id = ANY($1::bigint[])",
            list(order_ids),
        )
    }
    intent_ids = {o["intent_id"] for o in orders.values() if o["intent_id"]}
    rows = await pool.fetch(
        "SELECT id, client_order_id, origin, action, params, status, risk_checks, created_at,"
        " updated_at FROM order_intents WHERE id = ANY($1::uuid[])"
        " OR client_order_id = ANY($2::text[])",
        list(intent_ids),
        list(coids),
    )
    intents = {
        r["id"]: {
            **dict(r),
            "params": jload(r["params"]) or {},
            "risk_checks": jload(r["risk_checks"]),
        }
        for r in rows
    }
    by_coid = {i["client_order_id"]: i for i in intents.values() if i["client_order_id"]}
    deliveries = {
        r["intent_id"]: {**dict(r), "payload": jload(r["payload"]) or {}}
        for r in await pool.fetch(
            "SELECT intent_id, received_at, ip, payload FROM webhook_deliveries"
            " WHERE intent_id = ANY($1::uuid[])",
            list(intents),
        )
    }
    notes = {
        r["trade_key"]: {
            "note": r["note"],
            "tags": list(r["tags"]),
            "rating": r["rating"],
            "updated_at": r["updated_at"],
        }
        for r in await pool.fetch(
            "SELECT * FROM journal_notes WHERE trade_key = ANY($1::text[])",
            [t.key for t in trades],
        )
    }
    return {
        "orders": orders,
        "intents": intents,
        "by_coid": by_coid,
        "deliveries": deliveries,
        "notes": notes,
    }


def _intent_for(ctxd: dict[str, Any], fill: dict[str, Any]) -> tuple[Any, Any]:
    order = ctxd["orders"].get(fill["order_id"])
    intent = None
    if order and order["intent_id"]:
        intent = ctxd["intents"].get(order["intent_id"])
    if intent is None and fill.get("client_order_id"):
        intent = ctxd["by_coid"].get(fill["client_order_id"])
    return order, intent


async def _strategy_event(c: Ctx, origin: str, ts: datetime) -> dict[str, Any] | None:
    if not origin.startswith("strategy:"):
        return None
    r = await c.st.pool.fetchrow(
        "SELECT kind, detail, ts FROM strategy_events WHERE name = $1 AND ts <= $2"
        " AND ts > $2 - interval '2 hours' AND kind IN ('signal','entry','stop','trail','exit')"
        " ORDER BY ts DESC LIMIT 1",
        origin.split(":", 1)[1],
        ts + timedelta(seconds=5),
    )
    return {"kind": r["kind"], "detail": jload(r["detail"]) or {}} if r else None


async def _bars(c: Ctx, symbol: str, start: datetime, end: datetime) -> list[tuple[Any, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT high, low FROM candles WHERE symbol = $1 AND resolution = '1m'"
        " AND NOT is_mark AND ts >= $2 AND ts <= $3 ORDER BY ts LIMIT $4",
        symbol,
        start.replace(second=0, microsecond=0),
        end,
        MAX_BARS,
    )
    return [(r["high"], r["low"]) for r in rows if r["high"] is not None]


async def _mark_at(c: Ctx, symbol: str, ts: datetime) -> Decimal | None:
    v: Decimal | None = await c.st.pool.fetchval(
        "SELECT price FROM mark_prices WHERE symbol = $1 AND ts <= $2 AND ts > $2 - interval"
        " '2 minutes' ORDER BY ts DESC LIMIT 1",
        symbol,
        ts,
    )
    return v


async def explain(c: Ctx, t: Trade, ctxd: dict[str, Any], prod: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(UTC)
    cv, tick, long = prod["cv"], prod["tick"], t.direction > 0
    side = "long" if long else "short"
    entry, exit_ = t.entry_price, t.exit_price
    lev = await _leverage_at(c, t.symbol, t.opened_at, prod["default_leverage"])
    gross = pnl(t, cv, prod["inverse"])
    fees = est_fees(t, cv, prod["maker"], prod["taker"])
    net = gross - fees if gross is not None else None
    margin = (t.max_size * cv * entry / lev) if entry and lev else None
    roe = (net / margin * 100) if net is not None and margin else None

    # entry: what asked for it, how it filled
    first = t.legs[0]
    order, intent = _intent_for(ctxd, first.fill)
    delivery = ctxd["deliveries"].get(intent["id"]) if intent else None
    sev = await _strategy_event(
        c, str((intent or {}).get("origin") or first.fill.get("origin") or ""), first.fill["ts"]
    )
    entry_cause = cause(first, order, intent, delivery, sev, tick)
    params = (intent or {}).get("params") or {}
    sl = dec(params.get("bracket_stop_loss_price"))
    tp = dec(params.get("bracket_take_profit_price"))
    asked_at = intent["created_at"] if intent else None
    mark_then = await _mark_at(c, t.symbol, asked_at) if asked_at else None
    fill_px = Decimal(str(first.fill["price"]))
    slip_pct = None
    if mark_then:
        worse = (fill_px - mark_then) if long else (mark_then - fill_px)
        slip_pct = worse / mark_then * 100
    kind = str(params.get("kind") or (order or {}).get("order_type") or "").replace("_order", "")
    risk_ok = None
    if intent and isinstance(intent.get("risk_checks"), list):
        risk_ok = sum(1 for ch in intent["risk_checks"] if ch.get("ok"))

    # during
    end = t.closed_at or now
    bars = await _bars(c, t.symbol, t.opened_at, end)
    best, worst = excursions(t, bars)
    move = (lambda p: (p - entry) * t.direction * t.max_size * cv) if entry else None
    best_usd = move(best) if move and best is not None else None
    worst_usd = move(worst) if move and worst is not None else None
    stop_risk = abs(entry - sl) * t.max_size * cv if (entry and sl) else None
    r_mult = (net / stop_risk) if (net is not None and stop_risk) else None

    # exit
    exit_cause = None
    last = t.legs[-1]
    if t.closed:
        o2, i2 = _intent_for(ctxd, last.fill)
        d2 = ctxd["deliveries"].get(i2["id"]) if i2 else None
        sev2 = await _strategy_event(
            c, str((i2 or {}).get("origin") or last.fill.get("origin") or ""), last.fill["ts"]
        )
        exit_cause = cause(last, o2, i2, d2, sev2, tick)

    secs = ((t.closed_at or now) - t.opened_at).total_seconds()
    timeline = []
    if asked_at and asked_at < first.fill["ts"]:
        txt = f"Request received ({kind or 'order'} {first.fill['side']} {first.size})"
        if risk_ok is not None:
            txt += f"; Risk passed {risk_ok} checks"
        timeline.append({"ts": asked_at, "text": txt + "."})
    for g in t.legs:
        o, i = _intent_for(ctxd, g.fill)
        d = ctxd["deliveries"].get(i["id"]) if i else None
        why = cause(g, o, i, d, None, tick)["text"] if g.kind != "open" else entry_cause["text"]
        verb = {"open": "Opened", "add": "Added", "reduce": "Reduced", "close": "Closed"}[g.kind]
        role = f" ({g.fill['role']})" if g.fill.get("role") else ""
        timeline.append(
            {
                "ts": g.fill["ts"],
                "text": f"{verb} {g.size} @ {_p(g.fill['price'], tick)}{role}. {why}",
            }
        )

    story = []
    s1 = f"{side.capitalize()} {t.max_size} {t.symbol} at {_p(entry, tick)}. {entry_cause['text']}"
    if kind == "market" and slip_pct is not None:
        s1 += (
            f" The market order filled {abs(slip_pct):.3f}% "
            f"{'worse' if slip_pct > 0 else 'better'} than the mark when it was sent."
        )
    elif kind.startswith("limit") and asked_at:
        waited = (first.fill["ts"] - asked_at).total_seconds()
        s1 += f" The limit order rested {duration(max(0, waited))} before filling."
    s1 += f" Leverage {lev:g}x, margin about {_usd(margin).lstrip('+')}."
    if sl or tp:
        s1 += f" Bracket: stop-loss {_p(sl, tick)}, take-profit {_p(tp, tick)}."
    story.append(s1)
    if best is not None and entry:
        bp = (best - entry) / entry * 100 * t.direction
        wp = (worst - entry) / entry * 100 * t.direction if worst is not None else None
        s2 = (
            f"While open ({duration(secs)}), the best price was {_p(best, tick)} "
            f"({bp:+.2f}%, {_usd(best_usd)})"
        )
        if wp is not None:
            s2 += f" and the worst {_p(worst, tick)} ({wp:+.2f}%, {_usd(worst_usd)})"
        story.append(s2 + ".")
    if t.closed and exit_cause:
        story.append(f"Closed at {_p(exit_, tick)} after {duration(secs)}. {exit_cause['text']}")
    else:
        story.append(f"Still open after {duration(secs)}.")
    if gross is not None:
        s4 = f"Result: {_usd(gross)} gross, about {_usd(fees).lstrip('+')} in fees, {_usd(net)} net"
        if roe is not None:
            s4 += f" ({roe:+.1f}% on margin at {lev:g}x"
            s4 += f", {r_mult:+.2f}R)" if r_mult is not None else ")"
        story.append(s4 + ".")

    obs = observations(
        direction=t.direction,
        result=net if t.closed else None,
        best_usd=best_usd,
        worst_usd=worst_usd,
        stop_risk_usd=stop_risk,
        seconds=secs if t.closed else None,
        entry_slip_pct=slip_pct if kind == "market" else None,
        exit_source=exit_cause["source"] if exit_cause else None,
        fees=fees,
    )
    headline = (
        f"{side.capitalize()} {t.max_size} {t.symbol} · {entry_cause['source']}"
        f" → {exit_cause['source'] if exit_cause else 'open'}"
    )
    return {
        "key": t.key,
        "symbol": t.symbol,
        "side": side,
        "status": "closed" if t.closed else "open",
        "size": t.max_size,
        "entry_price": entry,
        "exit_price": exit_,
        "opened_at": t.opened_at,
        "closed_at": t.closed_at,
        "duration_s": secs,
        "leverage": lev,
        "margin": margin,
        "pnl": gross,
        "fees_est": fees,
        "net": net,
        "roe_pct": roe,
        "r_multiple": r_mult,
        "stop_loss": sl,
        "take_profit": tp,
        "best_price": best,
        "worst_price": worst,
        "best_usd": best_usd,
        "worst_usd": worst_usd,
        "entry_source": entry_cause["source"],
        "exit_source": exit_cause["source"] if exit_cause else None,
        "headline": headline,
        "story": story,
        "observations": obs,
        "timeline": timeline,
        "note": ctxd["notes"].get(t.key),
    }


@router.get("/journal")
async def journal(
    symbol: str | None = None,
    limit: int = Query(30, ge=1, le=200),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = await c.st.pool.fetch(
        "SELECT fill_id, order_id, client_order_id, origin, symbol, side, size, price, role,"
        " reason, ts FROM fills WHERE ts > $1 AND ($2::text IS NULL OR symbol = $2)"
        " ORDER BY ts, fill_id LIMIT $3",
        datetime.now(UTC) - LOOKBACK,
        symbol,
        MAX_FILLS,
    )
    trades = group_trades([dict(r) for r in rows])[-limit:][::-1]
    if not trades:
        return []
    prods = await _products(c)
    ctxd = await _context(c, trades)
    blank = {
        "cv": Decimal(1),
        "tick": None,
        "inverse": False,
        "maker": Decimal(0),
        "taker": Decimal(0),
        "default_leverage": None,
        "unit": "",
    }
    return [await explain(c, t, ctxd, prods.get(t.symbol, blank)) for t in trades]


@router.get("/journal/paper")
async def paper_journal(
    strategy: str | None = Query(None, max_length=64),
    symbol: str | None = Query(None, max_length=40),
    days: int = Query(30, ge=0, le=3650),  # 0 = all time
    limit: int = Query(500, ge=1, le=2000),
    c: Ctx = Depends(ctx),  # noqa: B008
) -> dict[str, Any]:
    """Paper (simulated) trades of the bot and the strategies, newest first: the ones that
    filled (not refused, not cancelled limit entries), with R = PnL / risk and the owner's
    notes (key `paper:<id>`). `strategies` lists every strategy with paper trades."""
    since = datetime.now(UTC) - timedelta(days=days) if days else None
    rows = await c.st.pool.fetch(
        "SELECT t.id, t.strategy, t.symbol, t.side, t.size, t.entry, t.stop_loss,"
        " t.take_profit, t.risk_usd, t.setup_id, coalesce(t.filled_at, t.opened_at) AS opened_at,"
        " t.closed_at, t.exit_price, t.result, t.pnl_usd, t.entry_kind,"
        " n.note, n.tags, n.rating"
        " FROM bot_trades_shown t LEFT JOIN journal_notes n ON n.trade_key = 'paper:' || t.id"
        " WHERE t.mode = 'paper' AND t.filled_at IS NOT NULL"
        " AND t.result IS DISTINCT FROM 'refused' AND t.result IS DISTINCT FROM 'cancelled'"
        " AND ($1::timestamptz IS NULL OR coalesce(t.filled_at, t.opened_at) > $1)"
        " AND ($2::text IS NULL OR t.strategy = $2) AND ($3::text IS NULL OR t.symbol = $3)"
        " ORDER BY coalesce(t.filled_at, t.opened_at) DESC, t.id DESC LIMIT $4",
        since,
        strategy,
        symbol,
        limit,
    )
    names = await c.st.pool.fetch(
        "SELECT DISTINCT strategy FROM bot_trades WHERE mode = 'paper' ORDER BY strategy"
    )
    trades = []
    for r in rows:
        risk = r["risk_usd"]
        pnl = r["pnl_usd"]
        closed = r["closed_at"] is not None
        end = r["closed_at"] or datetime.now(UTC)
        trades.append(
            {
                "key": f"paper:{r['id']}",
                "id": r["id"],
                "strategy": r["strategy"],
                "symbol": r["symbol"],
                "side": "long" if r["side"] == "buy" else "short",
                "size": r["size"],
                "entry": r["entry"],
                "exit_price": r["exit_price"],
                "stop_loss": r["stop_loss"],
                "take_profit": r["take_profit"],
                "risk_usd": risk,
                "pnl_usd": pnl,
                "r_multiple": (pnl / risk).quantize(Decimal("0.01"))
                if closed and pnl is not None and risk
                else None,
                "result": r["result"],
                "status": "closed" if closed else "open",
                "setup_id": r["setup_id"],
                "entry_kind": r["entry_kind"],
                "opened_at": r["opened_at"],
                "closed_at": r["closed_at"],
                "duration_s": int((end - r["opened_at"]).total_seconds()),
                "note": {"note": r["note"], "tags": list(r["tags"] or []), "rating": r["rating"]}
                if r["note"] is not None
                else None,
            }
        )
    return {"trades": trades, "strategies": [n["strategy"] for n in names]}


@router.put("/journal/{key}/note")
async def save_note(key: str, body: NoteBody, c: Ctx = Depends(ctx)) -> dict[str, Any]:  # noqa: B008
    if key.startswith("paper:"):
        pid = key.removeprefix("paper:")
        known = pid.isdigit() and await c.st.pool.fetchval(
            "SELECT 1 FROM bot_trades WHERE id = $1 AND mode = 'paper'", int(pid)
        )
    else:
        known = await c.st.pool.fetchval("SELECT 1 FROM fills WHERE fill_id = $1", key)
    if not known:
        raise HTTPException(404, {"error": "unknown_trade", "detail": key})
    tags = sorted({t.strip().lower()[:32] for t in body.tags if t.strip()})
    await c.st.pool.execute(
        "INSERT INTO journal_notes (trade_key, note, tags, rating, updated_by) VALUES"
        " ($1,$2,$3,$4,$5) ON CONFLICT (trade_key) DO UPDATE SET note = EXCLUDED.note,"
        " tags = EXCLUDED.tags, rating = EXCLUDED.rating, updated_by = EXCLUDED.updated_by,"
        " updated_at = now()",
        key,
        body.note,
        tags,
        body.rating,
        c.actor,
    )
    await c.audit("journal.note", key, tags=tags, rating=body.rating)
    return {"key": key, "note": body.note, "tags": tags, "rating": body.rating}
