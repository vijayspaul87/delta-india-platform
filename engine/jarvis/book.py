"""Jarvis's own book: trading by stages (docs/JARVIS.md §8).

Stage 1, PAPER: Jarvis opens trades with the `take_trade` tool when it sees a setup worth
taking (a strong key level holding or breaking, a pullback in the trend, a pattern it has
evidence for). They are bot_trades rows with strategy 'jarvis', mode 'paper', closed at the stop
or the target from 1m candles by the setups agent's paper bot, with fees; R = PnL / risk.

Stage 2, READY: when the paper record passes the readiness checks (record.readiness:
50+ trades, +0.10R a trade after fees, profit factor 1.3, both halves positive, drawdown <= 10R,
the last 20 positive), `propose_ready` puts an "I'm ready" card on the owner's screen (a
jarvis_live proposal). Rules decide this, not the model.

Stage 3, LIVE: only when the owner turned the book live (the card approved with step-up, or the
switch on the Jarvis screen; api/routes/jarvis.py checks readiness again). Then the same tool
sends an order intent (origin 'jarvis', market entry with its bracket stop and target) through
Risk -> Execution, through the live desk (engine/jarvis/livedesk.py):
Risk's limits, the kill switch and the testnet / production setting apply as always, and Jarvis
holds no keys. Live has its own small caps (jarvis_book: risk a trade, trades a day), never
opens on a symbol that has a position or a working entry, and goes back to paper by itself
after LIVE_STREAK losses in a row or LIVE_DAY_LOSS_R in a day.

Guards for every trade (all in code, not in the prompt): market entry at the last price; stop on
the right side, 0.1-5 % away; target at least MIN_RR; one open trade per symbol; a daily cap;
refused while its own circuit breaker (desk.circuit, strategy 'jarvis') is halted or cooling.
Its second opinions on other bots' trades are graded too (jarvis_verdicts).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal as D
from typing import Any

from engine.analysis.record import readiness
from engine.common import jsonx
from engine.common.trading.products import product_info, size_for
from engine.common.trading.streams import ALERTS
from engine.jarvis import desk, watch

STRATEGY = "jarvis"
ACTOR = "agent:jarvis"
MIN_RR = 1.2
LIVE_STREAK = 3  # live losses in a row -> back to paper
LIVE_DAY_LOSS_R = 2.0  # live R lost in a UTC day -> back to paper
REPROPOSE_DAYS = 3  # after a rejected / expired "I'm ready", ask again at most this often
MIN_STOP_PCT, MAX_STOP_PCT = 0.1, 5.0
SETUPS = ("key_level_bounce", "key_level_break", "trend_pullback", "range", "momentum",
          "reversal", "other")  # fmt: skip


class Refused(Exception):
    """A paper trade the guards do not allow (the message says why)."""


def plan_check(side: str, price: float, stop: float, target: float) -> tuple[float, float]:
    """(stop %, reward:risk) or Refused. Pure: the shape rules for a trade plan."""
    if side not in ("buy", "sell"):
        raise Refused("side must be buy or sell")
    if price <= 0:
        raise Refused("no price yet for this symbol")
    risk = price - stop if side == "buy" else stop - price
    reward = target - price if side == "buy" else price - target
    if risk <= 0:
        raise Refused(f"the stop must be {'below' if side == 'buy' else 'above'} the price"
                      f" ({price:,.2f})")  # fmt: skip
    if reward <= 0:
        raise Refused(f"the target must be {'above' if side == 'buy' else 'below'} the price")
    pct = risk / price * 100
    if pct < MIN_STOP_PCT or pct > MAX_STOP_PCT:
        raise Refused(f"stop {pct:.2f}% away: keep it {MIN_STOP_PCT}-{MAX_STOP_PCT}%")
    rr = reward / risk
    if rr < MIN_RR:
        raise Refused(f"target is {rr:.2f}R: need at least {MIN_RR}R")
    return round(pct, 3), round(rr, 2)


async def last_price(pool: Any, symbol: str) -> float | None:
    closes = await watch.closes_1m(pool, symbol, 10)
    return closes[-1] if closes else None


async def state(pool: Any) -> dict[str, Any]:
    """The book's switch and live caps (jarvis_book; paper if the row is missing)."""
    r = await pool.fetchrow("SELECT * FROM jarvis_book WHERE id = 1")
    if r is None:
        return {"mode": "paper", "live_risk_usd": 2.0, "live_max_day": 2, "demoted_at": None,
                "demote_reason": None}  # fmt: skip
    return {"mode": r["mode"], "live_risk_usd": float(r["live_risk_usd"]),
            "live_max_day": int(r["live_max_day"]), "demoted_at": r["demoted_at"],
            "demote_reason": r["demote_reason"]}  # fmt: skip


async def paper_rs(pool: Any) -> list[float]:
    rows = await pool.fetch(
        "SELECT r_mult FROM bot_trades WHERE strategy = $1 AND mode = 'paper'"
        " AND r_mult IS NOT NULL AND result IS DISTINCT FROM 'refused' ORDER BY closed_at",
        STRATEGY,
    )
    return [float(r["r_mult"]) for r in rows]


def _desk(pool: Any, bus: Any) -> Any:
    from engine.jarvis.livedesk import LiveDesk

    return LiveDesk(pool, bus, origin=STRATEGY, actor=ACTOR)


async def open_trade(
    pool: Any, bus: Any, settings: Any, *, symbol: str, side: str, stop: float, target: float,
    setup: str, reason: str, confidence: float | None = None, task_id: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Open one trade in Jarvis's book (paper, or live if the owner turned it live), or raise
    Refused."""
    st = await state(pool)
    live = st["mode"] == "live"
    if st["mode"] == "off":
        raise Refused("the owner turned your book off")
    if not live and not settings.jarvis_paper:
        raise Refused("your paper book is turned off (JARVIS_PAPER=false)")
    if not live:
        from engine.analysis import paperquality

        if why := await paperquality.block(pool, STRATEGY, symbol):
            raise Refused(why)
    now = now or datetime.now(UTC)
    price = await last_price(pool, symbol)
    if price is None:
        raise Refused(f"no recent price for {symbol}")
    pct, rr = plan_check(side, price, stop, target)
    if await pool.fetchval(
        "SELECT 1 FROM bot_trades WHERE strategy = $1 AND symbol = $2 AND closed_at IS NULL",
        STRATEGY, symbol,
    ):  # fmt: skip
        raise Refused(f"you already have an open {symbol} trade (one at a time)")
    mode = "live" if live else "paper"
    if live:
        today = await pool.fetchval(
            "SELECT count(*) FROM bot_trades WHERE strategy = $1 AND mode = 'live'"
            " AND opened_at >= date_trunc('day', $2::timestamptz)"
            " AND result IS DISTINCT FROM 'refused'",
            STRATEGY, now,
        )  # fmt: skip
        cap = st["live_max_day"]
    else:
        today = await pool.fetchval(
            "SELECT count(*) FROM bot_trades WHERE strategy = $1 AND symbol = $2"
            " AND mode = 'paper' AND opened_at >= date_trunc('day', $3::timestamptz)",
            STRATEGY, symbol, now,
        )  # fmt: skip
        cap = settings.jarvis_paper_max_day
    if today >= cap:
        raise Refused(f"{today} {mode} trades today{'' if live else ' on ' + symbol}: the cap"
                      f" is {cap}")  # fmt: skip
    cb = await desk.circuit(pool, strategy=STRATEGY, symbol=symbol, now=now)
    if cb.state != "TRADING_ALLOWED":
        raise Refused(f"your circuit breaker says {cb.state}: {cb.text()}")
    if not await pool.fetchval(
        "SELECT contract_value FROM products WHERE symbol = $1 AND contract_value > 0", symbol
    ):
        raise Refused(f"no contract details for {symbol} yet (products): cannot size")
    info = await product_info(pool, symbol)
    risk_usd = st["live_risk_usd"] if live else settings.jarvis_paper_risk_usd
    size = size_for(risk_usd, abs(price - stop), info["cv"])
    if size < 1:
        raise Refused(f"${risk_usd:g} risk is less than one contract with that stop: move the"
                      " stop closer")  # fmt: skip
    ref = f"jarvis:{task_id or 0}:{symbol}:{int(now.timestamp())}"
    reg = await desk.regime(pool, symbol)
    ctx = {"setup": setup if setup in SETUPS else "other", "setup_name": setup,
           "reason": reason[:500], "confidence": confidence, "task": task_id,
           "regime": reg.zone, "rr": rr, "stop_pct": pct}  # fmt: skip
    if live:
        d = _desk(pool, bus)
        why = await d.why_not(symbol)
        if why:
            raise Refused(f"no live order: {why}")
        coins = D(size) * D(str(info["cv"]))
        row = await d.open(
            symbol, side, size, D(str(price)), D(str(stop)), D(str(target)), ref,
            (abs(D(str(price)) - D(str(stop))) * coins).quantize(D("0.0001")), "{}",
        )  # fmt: skip
        if row is None:
            raise Refused(f"you already have an open live {symbol} trade")
        await bus.publish_json(ALERTS, "bot.open", {
            "severity": "important", "agent": f"jarvis:{row['id']}:open",
            "title": f"JARVIS LIVE {side.upper()} {size} {symbol} @ ~{price:,.2f}",
            "note": f"stop {stop:,.2f}, target {target:,.2f} ({rr}R). {reason[:300]}",
            "strategy": STRATEGY, "mode": "live", "trade_id": row["id"], "symbol": symbol,
            "side": side, "size": size, "entry": str(price), "stop": str(stop),
            "target": str(target),
        })  # fmt: skip
    else:
        from engine.agents.setups.bot import open_paper_trade

        row = await open_paper_trade(
            pool, bus, STRATEGY, symbol, side, size, D(str(price)), D(str(stop)),
            D(str(target)), ref,
        )  # fmt: skip
        if row is None:
            raise Refused(f"you already have an open {symbol} paper trade")
    await pool.execute(
        "UPDATE bot_trades SET context = $2::jsonb WHERE id = $1",
        row["id"], jsonx.dumps(ctx).decode(),
    )  # fmt: skip
    return {**row, "context": ctx, "price": price, "rr": rr, "stop_pct": pct, "mode": mode}


# ------------------------------------------------------------------ live: follow and grade


async def sync_live(pool: Any, bus: Any) -> list[dict[str, Any]]:
    """Follow open live trades on Delta (through the platform's own records: intents, fills,
    positions): a refused entry, the real fill price, the close by the bracket stop / target.
    Grades the close in R and puts the book back to paper after too many losses."""
    d = _desk(pool, bus)
    out = []
    for t in await pool.fetch(
        "SELECT * FROM bot_trades WHERE strategy = $1 AND mode = 'live' AND closed_at IS NULL",
        STRATEGY,
    ):
        s = await d.status(t)
        sym = t["symbol"]
        if s.state == "refused":
            await pool.execute(
                "UPDATE bot_trades SET closed_at = now(), result = 'refused',"
                " exit_reason = 'refused', note = $2 WHERE id = $1",
                t["id"], s.reason,
            )  # fmt: skip
            await bus.publish_json(ALERTS, "bot.refused", {
                "severity": "important", "agent": f"jarvis:{t['id']}:refused",
                "title": f"JARVIS LIVE {sym}: entry refused", "note": s.reason, "symbol": sym,
            })  # fmt: skip
            out.append({"id": t["id"], "state": "refused"})
            continue
        if s.entry is not None and t["filled_at"] is None:
            await pool.execute(
                "UPDATE bot_trades SET filled_at = now(), entry = $2 WHERE id = $1",
                t["id"], D(str(s.entry)),
            )  # fmt: skip
            t = await pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
        if s.state != "flat" or s.exit is None:
            continue
        out.append(await _close_live(pool, bus, t, s.exit))
    if out:
        await _demote_if_losing(pool, bus)
    return out


async def _close_live(pool: Any, bus: Any, t: Any, exit_px: float) -> dict[str, Any]:
    from engine.agents.setups.bot import trade_pnl

    info = await product_info(pool, t["symbol"])
    tp, sl = float(t["take_profit"]), float(t["stop_loss"])
    result = "tp" if abs(exit_px - tp) < abs(exit_px - sl) else "sl"
    pnl, fees = trade_pnl(
        t["side"], D(str(t["entry"])), D(str(exit_px)), int(t["size"]), D(str(info["cv"])),
        D(str(info["maker"])), D(str(info["taker"])), result,
    )  # fmt: skip
    risk = D(str(t["risk_usd"] or 0)) or D(1)
    r = (pnl / risk).quantize(D("0.001"))
    await pool.execute(
        "UPDATE bot_trades SET closed_at = now(), exit_price = $2, result = $3, pnl_usd = $4,"
        " fees_usd = $5, exit_reason = $3, r_mult = $6 WHERE id = $1",
        t["id"], D(str(exit_px)), result, pnl, fees, r,
    )  # fmt: skip
    why = "target" if result == "tp" else "stop"
    await bus.publish_json(ALERTS, "bot.close", {
        "severity": "important", "agent": f"jarvis:{t['id']}:close",
        "title": f"JARVIS LIVE {t['symbol']} {why}: {r:+}R ({'+' if pnl >= 0 else '-'}"
                 f"${abs(pnl):.2f})",
        "strategy": STRATEGY, "strategy_name": "Jarvis", "mode": "live", "symbol": t["symbol"],
        "side": t["side"], "size": t["size"], "entry": str(t["entry"]), "exit": str(exit_px),
        "result": why, "pnl": str(pnl), "trade_id": t["id"],
    })  # fmt: skip
    return {"id": t["id"], "state": "closed", "result": result, "r": float(r)}


def losing(rs_recent: list[float], today_r: float) -> str | None:
    """Why a live book should go back to paper (None: keep going). Pure.
    rs_recent: the last live results, newest last."""
    last = rs_recent[-LIVE_STREAK:]
    if len(last) == LIVE_STREAK and all(x <= 0 for x in last):
        return f"{LIVE_STREAK} live losses in a row"
    if today_r <= -LIVE_DAY_LOSS_R:
        return f"{today_r:+.2f}R lost live today (limit -{LIVE_DAY_LOSS_R:g}R)"
    return None


async def _demote_if_losing(pool: Any, bus: Any) -> str | None:
    if (await state(pool))["mode"] != "live":
        return None
    rows = await pool.fetch(
        "SELECT r_mult, closed_at >= date_trunc('day', now()) AS today FROM bot_trades"
        " WHERE strategy = $1 AND mode = 'live' AND r_mult IS NOT NULL"
        " ORDER BY closed_at DESC LIMIT 20",
        STRATEGY,
    )
    rs = [float(r["r_mult"]) for r in rows][::-1]
    why = losing(rs, sum(float(r["r_mult"]) for r in rows if r["today"]))
    if why is None:
        return None
    await pool.execute(
        "UPDATE jarvis_book SET mode = 'paper', demoted_at = now(), demote_reason = $1,"
        " updated_by = 'agent:jarvis', updated_at = now() WHERE id = 1",
        why,
    )
    await bus.publish_json(ALERTS, "jarvis.demote", {
        "severity": "critical", "agent": "jarvis:demote",
        "title": f"JARVIS back to PAPER: {why}",
        "note": "No new live orders. Open trades keep their stop and target on Delta. Turn"
                " live back on from the Jarvis screen (needs your code and a ready record).",
    })  # fmt: skip
    return why


# ------------------------------------------------------------------ stage 2: "I'm ready"


async def propose_ready(pool: Any, bus: Any) -> int | None:
    """Rules, not the model: when the paper record passes every readiness check and the book is
    paper, put one "I'm ready" card (a jarvis_live proposal) on the owner's screen. Asks again
    only REPROPOSE_DAYS after a rejected / expired one. Returns the proposal id."""
    st = await state(pool)
    if st["mode"] != "paper":
        return None
    rs = await paper_rs(pool)
    ready = readiness(rs)
    if not ready["ready"]:
        return None
    if await pool.fetchval(
        "SELECT 1 FROM jarvis_proposals WHERE kind = 'jarvis_live'"
        " AND (status = 'pending' AND expires_at > now()"
        "      OR ts > now() - make_interval(days => $1))",
        REPROPOSE_DAYS,
    ):
        return None
    rec = await record(pool)
    win = round((rec["win_rate"] or 0) * 100)
    why = (
        f"My paper book passed every readiness check: {rec['trades']} trades,"
        f" {rec['avg_r'] or 0:+.2f}R a trade, {rec['total_r']:+.2f}R in all, {win}% won,"
        f" profit factor {rec['pf'] or 0:.2f}. I am ready to place real orders, small:"
        f" ${st['live_risk_usd']:g} a trade, {st['live_max_day']} a day, through Risk ->"
        f" Execution. I go back to paper by myself after {LIVE_STREAK} live losses in a row."
    )
    ev = "\n".join(f"{'ok' if c['ok'] else 'no'}  {c['text']}" for c in rec["checks"])
    pid = await pool.fetchval(
        "INSERT INTO jarvis_proposals (kind, symbol, args, title, why, evidence, expires_at)"
        " VALUES ('jarvis_live', 'ALL', '{}'::jsonb, $1, $2, $3, now() + interval '3 days')"
        " ON CONFLICT DO NOTHING RETURNING id",
        "Jarvis: I'm ready to place real orders (turn my book LIVE)", why, ev,
    )  # fmt: skip
    if pid is not None:
        await bus.publish_json(ALERTS, "jarvis.proposal", {
            "severity": "important", "agent": f"jarvis:proposal:{pid}",
            "title": "JARVIS: I'm ready to place real orders", "note": why + " Approve or"
            " reject on the Jarvis screen (approving needs your code).",
        })  # fmt: skip
    return int(pid) if pid is not None else None


# ------------------------------------------------------------------ the record


async def record(pool: Any) -> dict[str, Any]:
    """Jarvis's paper record: readiness checks, by setup, open trades, the last trades, and how
    right its second opinions were."""
    rows = await pool.fetch(
        "SELECT id, symbol, side, entry, stop_loss, take_profit, opened_at, closed_at, result,"
        " r_mult, pnl_usd, context FROM bot_trades_shown"
        " WHERE strategy = $1 AND mode = 'paper'"
        " AND result IS DISTINCT FROM 'refused' ORDER BY opened_at",
        STRATEGY,
    )
    closed = [r for r in rows if r["closed_at"] is not None and r["r_mult"] is not None]
    rs = [float(r["r_mult"]) for r in closed]
    ready = readiness(rs)
    st = await state(pool)
    live_rows = await pool.fetch(
        "SELECT id, symbol, side, entry, stop_loss, take_profit, opened_at, closed_at, result,"
        " r_mult, pnl_usd, context, mode FROM bot_trades WHERE strategy = $1 AND mode = 'live'"
        " AND result IS DISTINCT FROM 'refused' ORDER BY opened_at",
        STRATEGY,
    )
    live_closed = [r for r in live_rows if r["closed_at"] is not None and r["r_mult"] is not None]
    live_rs = [float(r["r_mult"]) for r in live_closed]
    by: dict[str, list[float]] = {}
    for r in closed:
        ctx = _ctx(r["context"])
        by.setdefault(str(ctx.get("setup") or "other"), []).append(float(r["r_mult"]))
    return {
        "ready": ready["ready"],
        "checks": ready["checks"],
        "trades": ready["trades"],
        "avg_r": ready["avg_r"],
        "total_r": round(sum(rs), 2),
        "win_rate": round(sum(1 for x in rs if x > 0) / len(rs), 3) if rs else None,
        "pf": ready["pf"],
        "by_setup": [
            {"setup": k, "trades": len(v), "total_r": round(sum(v), 2)}
            for k, v in sorted(by.items(), key=lambda kv: -sum(kv[1]))
        ],
        "open": [_trade(r) for r in rows if r["closed_at"] is None]
        + [_trade(r) for r in live_rows if r["closed_at"] is None],
        "recent": [_trade(r) for r in closed[-8:]][::-1],
        "verdicts": await verdict_score(pool),
        "debates": await debate_score(pool),
        "mode": st["mode"],
        "live": {
            "risk_usd": st["live_risk_usd"],
            "max_day": st["live_max_day"],
            "trades": len(live_rs),
            "total_r": round(sum(live_rs), 2),
            "win_rate": round(sum(1 for x in live_rs if x > 0) / len(live_rs), 3)
            if live_rs
            else None,
            "pnl_usd": round(sum(float(r["pnl_usd"] or 0) for r in live_closed), 2),
            "recent": [_trade(r) for r in live_closed[-5:]][::-1],
            "demoted_at": st["demoted_at"].isoformat() if st["demoted_at"] else None,
            "demote_reason": st["demote_reason"],
        },
    }


def _ctx(v: Any) -> dict[str, Any]:
    if not v:
        return {}
    return jsonx.loads(v) if isinstance(v, str | bytes) else dict(v)


def _trade(r: Any) -> dict[str, Any]:
    ctx = _ctx(r["context"])
    return {
        "id": r["id"], "symbol": r["symbol"], "side": r["side"], "entry": float(r["entry"]),
        "stop": float(r["stop_loss"]), "target": float(r["take_profit"]),
        "opened_at": r["opened_at"].isoformat(),
        "closed_at": r["closed_at"].isoformat() if r["closed_at"] else None,
        "result": r["result"], "r": float(r["r_mult"]) if r["r_mult"] is not None else None,
        "setup": ctx.get("setup"), "reason": ctx.get("reason"),
        "mode": r.get("mode") or "paper",
    }  # fmt: skip


def record_text(rec: dict[str, Any]) -> str:
    v = rec["verdicts"]
    setups = ", ".join(
        f"{b['setup']} {b['trades']} trades {b['total_r']:+.2f}R" for b in rec["by_setup"]
    )
    opened = "; ".join(
        f"{t['symbol']} {t['side']} @ {t['entry']:,.2f} SL {t['stop']:,.2f}"
        f" TP {t['target']:,.2f} ({t['setup']}{', LIVE' if t['mode'] == 'live' else ''})"
        for t in rec["open"]
    )
    win = round((rec["win_rate"] or 0) * 100)
    out = [
        f"Your book is {rec['mode'].upper()} (paper = practice; live = real orders, only the"
        " owner switches it).",
        f"Paper record (strategy jarvis): {rec['trades']} closed trades, total"
        f" {rec['total_r']:+.2f}R, {rec['avg_r'] or 0:+.2f}R a trade, win rate {win}%,"
        f" profit factor {rec['pf'] or 0:.2f}.",
        "Ready for live by the numbers: " + ("YES" if rec["ready"] else "not yet") + ".",
        *[f"  {'ok' if c['ok'] else 'no'}  {c['text']}" for c in rec["checks"]],
        "By setup: " + (setups or "none yet"),
        "Open: " + (opened or "none"),
        f"Second opinions: {v['text']}",
        f"Chart debates: {rec['debates']['text']}" if rec.get("debates") else "Chart debates: none",
    ]
    lv = rec["live"]
    if lv["trades"] or rec["mode"] == "live":
        out.append(f"Live: {lv['trades']} closed trades, {lv['total_r']:+.2f}R,"
                   f" ${lv['pnl_usd']:+.2f}; caps ${lv['risk_usd']:g} a trade,"
                   f" {lv['max_day']} a day.")  # fmt: skip
    if lv["demote_reason"]:
        out.append(f"Last put back to paper: {lv['demote_reason']}.")
    return "\n".join(out)


# ------------------------------------------------------------------ second-opinion grading

VERDICT = re.compile(r"verdict\W*\s*(AGREE|CAUTION|DISAGREE)\b", re.IGNORECASE)


def parse_verdict(answer: str | None) -> str | None:
    m = VERDICT.search(answer or "")
    return m.group(1).upper() if m else None


async def save_verdict(pool: Any, task_id: int) -> str | None:
    """After a setup_* thought: store its verdict against the trade it was about."""
    t = await pool.fetchrow("SELECT trigger_kind, answer FROM jarvis_tasks WHERE id = $1", task_id)
    if t is None or not str(t["trigger_kind"]).startswith("setup_"):
        return None
    v = parse_verdict(t["answer"])
    d = await pool.fetchval(
        "SELECT detail FROM jarvis_steps WHERE task_id = $1 AND kind = 'trigger' ORDER BY id"
        " LIMIT 1",
        task_id,
    )
    det = _ctx(d)
    trade = det.get("trade_id")
    if v is None or trade is None:
        return None
    await pool.execute(
        "INSERT INTO jarvis_verdicts (task_id, trade_id, symbol, strategy, verdict)"
        " VALUES ($1, $2, $3, $4, $5) ON CONFLICT (trade_id) DO NOTHING",
        task_id, int(trade), str(det.get("symbol") or ""), str(det.get("strategy") or ""), v,
    )  # fmt: skip
    return v


async def verdict_score(pool: Any) -> dict[str, Any]:
    rows = await pool.fetch(
        "SELECT v.verdict, coalesce(t.r_mult, t.pnl_usd / NULLIF(t.risk_usd, 0)) AS r"
        " FROM jarvis_verdicts v JOIN bot_trades t ON t.id = v.trade_id"
        " WHERE t.closed_at IS NOT NULL AND t.result IS DISTINCT FROM 'refused'"
    )
    agree = [float(r["r"]) for r in rows if r["verdict"] == "AGREE" and r["r"] is not None]
    dis = [float(r["r"]) for r in rows if r["verdict"] == "DISAGREE" and r["r"] is not None]
    a_ok = sum(1 for x in agree if x > 0)
    d_ok = sum(1 for x in dis if x <= 0)
    n = len(agree) + len(dis)
    acc = round((a_ok + d_ok) / n, 3) if n else None
    text = (
        f"AGREE right {a_ok} of {len(agree)}, DISAGREE right {d_ok} of {len(dis)}"
        + (f" ({round(acc * 100)}% right)" if acc is not None else "")
        if n
        else "none graded yet"
    )
    return {"agree": len(agree), "agree_right": a_ok, "disagree": len(dis),
            "disagree_right": d_ok, "accuracy": acc, "text": text}  # fmt: skip


# ------------------------------------------------------------------ chart debates, graded

DEBATE_HOLD_H = 72  # a debated plan that hits neither stop nor target in 3 days: expired
DEBATE_MIN_AGE_S = 300  # the candles after the debate need to be stored first


def grade_plan(side: str, entry: float, stop: float, target: float,
               bars: list[tuple[float, float, float]]) -> tuple[str, float] | None:  # fmt: skip
    """The plan taken at `entry` when it was debated, on 1m (high, low, close) bars after it:
    ('stop' | 'target', R), the stop winning a bar that touches both; None if neither yet.
    R before fees (the debate grades the call, not the costs)."""
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    buy = side == "buy"
    for h, lo, _c in bars:
        if (lo <= stop) if buy else (h >= stop):
            return "stop", -1.0
        if (h >= target) if buy else (lo <= target):
            return "target", round(abs(target - entry) / risk, 3)
    return None


async def save_debate(pool: Any, task_id: int) -> str | None:
    """After a debate thought: store its verdict on the debate row (graded later)."""
    row = await pool.fetchrow(
        "SELECT d.id, t.answer FROM jarvis_debates d JOIN jarvis_tasks t ON t.id = d.task_id"
        " WHERE d.task_id = $1 AND d.verdict IS NULL",
        task_id,
    )
    if row is None:
        return None
    v = parse_verdict(row["answer"])
    if v is not None:
        await pool.execute("UPDATE jarvis_debates SET verdict = $2 WHERE id = $1", row["id"], v)
    return v


async def grade_debates(pool: Any, now: datetime | None = None) -> int:
    """Replay every debated plan with a verdict on the 1m candles after it: target, stop, or
    expired after DEBATE_HOLD_H hours (R at the last close). Returns how many were graded."""
    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT * FROM jarvis_debates WHERE verdict IS NOT NULL AND graded_at IS NULL"
        " AND ts < $1::timestamptz - make_interval(secs => $2::int) ORDER BY ts LIMIT 50",
        now, DEBATE_MIN_AGE_S,
    )  # fmt: skip
    done = 0
    for d in rows:
        bars = await pool.fetch(
            "SELECT high::float8 AS h, low::float8 AS l, close::float8 AS c FROM candles"
            " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark AND ts >= $2"
            " AND ts < $2 + make_interval(hours => $3) ORDER BY ts",
            d["symbol"], d["ts"], DEBATE_HOLD_H,
        )  # fmt: skip
        hlc = [(r["h"], r["l"], r["c"]) for r in bars]
        entry, stop, target = float(d["entry"]), float(d["stop"]), float(d["target"])
        got: tuple[str, float | None] | None = grade_plan(d["side"], entry, stop, target, hlc)
        if got is None:
            if (now - d["ts"]).total_seconds() < DEBATE_HOLD_H * 3600:
                continue
            sign = 1 if d["side"] == "buy" else -1
            # no candles in the whole window (a symbol not collected): closed unscored, so it
            # does not wait for ever at the head of the queue
            r = round(sign * (hlc[-1][2] - entry) / abs(entry - stop), 3) if hlc else None
            got = ("expired", r)
        await pool.execute(
            "UPDATE jarvis_debates SET outcome = $2, r = $3, graded_at = $4 WHERE id = $1",
            d["id"], got[0], got[1], now,
        )  # fmt: skip
        done += 1
    return done


async def debate_score(pool: Any) -> dict[str, Any]:
    """How the chart debates' verdicts held up: AGREE is right when the plan made money,
    DISAGREE when it did not; CAUTION is counted, not scored."""
    rows = await pool.fetch(
        "SELECT verdict, r::float8 AS r FROM jarvis_debates WHERE graded_at IS NOT NULL"
        " AND r IS NOT NULL"
    )
    agree = [r["r"] for r in rows if r["verdict"] == "AGREE"]
    dis = [r["r"] for r in rows if r["verdict"] == "DISAGREE"]
    caution = [r["r"] for r in rows if r["verdict"] == "CAUTION"]
    a_ok = sum(1 for x in agree if x > 0)
    d_ok = sum(1 for x in dis if x <= 0)
    n = len(agree) + len(dis)
    acc = round((a_ok + d_ok) / n, 3) if n else None
    waiting = await pool.fetchval(
        "SELECT count(*) FROM jarvis_debates WHERE graded_at IS NULL AND verdict IS NOT NULL"
    )
    text = (
        f"AGREE right {a_ok} of {len(agree)}, DISAGREE right {d_ok} of {len(dis)}"
        + (f" ({round(acc * 100)}% right)" if acc is not None else "")
        + (f", CAUTION {len(caution)}" if caution else "")
        if n or caution
        else "none graded yet"
    ) + (f"; {waiting} waiting for the price to decide" if waiting else "")
    return {"agree": len(agree), "agree_right": a_ok, "disagree": len(dis),
            "disagree_right": d_ok, "caution": len(caution), "accuracy": acc,
            "waiting": int(waiting), "text": text}  # fmt: skip


async def recent_debates(pool: Any, limit: int = 10) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT id, ts, symbol, side, entry::float8 AS entry, stop::float8 AS stop,"
        " target::float8 AS target, source, verdict, outcome, r::float8 AS r FROM jarvis_debates"
        " ORDER BY id DESC LIMIT $1",
        limit,
    )
    return [dict(r) for r in rows]
