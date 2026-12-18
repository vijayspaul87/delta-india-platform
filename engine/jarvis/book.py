"""Jarvis's own PAPER book: stage 1 of trading (docs/JARVIS.md, "Trading by stages").

Jarvis opens paper trades with the `paper_trade` tool when it sees a setup worth taking (a
strong key level holding or breaking, a pullback in the trend, a pattern it has evidence
for). They are bot_trades rows with strategy 'jarvis', mode 'paper', closed at the stop or the
target from 1m candles by the setups agent's paper bot, with fees; R = PnL / risk. No order is
ever sent: there is no live path here at all.

Guards (all in code, not in the prompt): market entry at the last price; stop on the right
side, 0.1-5 % away; target at least MIN_RR; sized to JARVIS_PAPER_RISK_USD; one open trade
per symbol; JARVIS_PAPER_MAX_DAY a day per symbol; refused while its own circuit breaker
(desk.circuit, strategy 'jarvis') is halted or cooling down.

Its record is judged by the autopilot's readiness checks (review.readiness: 50+ trades,
+0.10R a trade after fees, profit factor 1.3, both halves positive, drawdown <= 10R, the last
20 positive). Its second opinions on other bots' trades are graded too (jarvis_verdicts).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal as D
from typing import Any

import orjson

from engine.autopilot.data import product_info
from engine.autopilot.policy import size_for
from engine.autopilot.review import readiness
from engine.jarvis import desk, watch

STRATEGY = "jarvis"
MIN_RR = 1.2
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


async def open_trade(
    pool: Any, bus: Any, settings: Any, *, symbol: str, side: str, stop: float, target: float,
    setup: str, reason: str, confidence: float | None = None, task_id: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Open one paper trade in Jarvis's book, or raise Refused."""
    if not settings.jarvis_paper:
        raise Refused("your paper book is turned off (JARVIS_PAPER=false)")
    now = now or datetime.now(UTC)
    price = await last_price(pool, symbol)
    if price is None:
        raise Refused(f"no recent price for {symbol}")
    pct, rr = plan_check(side, price, stop, target)
    if await pool.fetchval(
        "SELECT 1 FROM bot_trades WHERE strategy = $1 AND symbol = $2 AND closed_at IS NULL",
        STRATEGY, symbol,
    ):  # fmt: skip
        raise Refused(f"you already have an open {symbol} paper trade (one at a time)")
    today = await pool.fetchval(
        "SELECT count(*) FROM bot_trades WHERE strategy = $1 AND symbol = $2"
        " AND opened_at >= date_trunc('day', $3::timestamptz)",
        STRATEGY, symbol, now,
    )  # fmt: skip
    if today >= settings.jarvis_paper_max_day:
        raise Refused(f"{today} {symbol} paper trades today: the cap is"
                      f" {settings.jarvis_paper_max_day}")  # fmt: skip
    cb = await desk.circuit(pool, strategy=STRATEGY, symbol=symbol, now=now)
    if cb.state != "TRADING_ALLOWED":
        raise Refused(f"your circuit breaker says {cb.state}: {cb.text()}")
    if not await pool.fetchval(
        "SELECT contract_value FROM products WHERE symbol = $1 AND contract_value > 0", symbol
    ):
        raise Refused(f"no contract details for {symbol} yet (products): cannot size")
    info = await product_info(pool, symbol)
    size = size_for(settings.jarvis_paper_risk_usd, abs(price - stop), info["cv"])
    if size < 1:
        raise Refused(f"${settings.jarvis_paper_risk_usd:g} risk is less than one contract with"
                      " that stop: move the stop closer")  # fmt: skip
    from engine.agents.setups.bot import open_paper_trade

    row = await open_paper_trade(
        pool, bus, STRATEGY, symbol, side, size, D(str(price)), D(str(stop)), D(str(target)),
        f"jarvis:{task_id or 0}:{int(now.timestamp())}",
    )  # fmt: skip
    if row is None:
        raise Refused(f"you already have an open {symbol} paper trade")
    reg = await desk.regime(pool, symbol)
    ctx = {"setup": setup if setup in SETUPS else "other", "setup_name": setup,
           "reason": reason[:500], "confidence": confidence, "task": task_id,
           "regime": reg.zone, "rr": rr, "stop_pct": pct}  # fmt: skip
    await pool.execute(
        "UPDATE bot_trades SET context = $2::jsonb WHERE id = $1",
        row["id"], orjson.dumps(ctx).decode(),
    )  # fmt: skip
    return {**row, "context": ctx, "price": price, "rr": rr, "stop_pct": pct}


# ------------------------------------------------------------------ the record


async def record(pool: Any) -> dict[str, Any]:
    """Jarvis's paper record: readiness checks, by setup, open trades, the last trades, and how
    right its second opinions were."""
    rows = await pool.fetch(
        "SELECT id, symbol, side, entry, stop_loss, take_profit, opened_at, closed_at, result,"
        " r_mult, pnl_usd, context FROM bot_trades WHERE strategy = $1 AND mode = 'paper'"
        " AND result IS DISTINCT FROM 'refused' ORDER BY opened_at",
        STRATEGY,
    )
    closed = [r for r in rows if r["closed_at"] is not None and r["r_mult"] is not None]
    rs = [float(r["r_mult"]) for r in closed]
    ready = readiness(rs)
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
        "open": [_trade(r) for r in rows if r["closed_at"] is None],
        "recent": [_trade(r) for r in closed[-8:]][::-1],
        "verdicts": await verdict_score(pool),
    }


def _ctx(v: Any) -> dict[str, Any]:
    if not v:
        return {}
    return orjson.loads(v) if isinstance(v, str | bytes) else dict(v)


def _trade(r: Any) -> dict[str, Any]:
    ctx = _ctx(r["context"])
    return {
        "id": r["id"], "symbol": r["symbol"], "side": r["side"], "entry": float(r["entry"]),
        "stop": float(r["stop_loss"]), "target": float(r["take_profit"]),
        "opened_at": r["opened_at"].isoformat(),
        "closed_at": r["closed_at"].isoformat() if r["closed_at"] else None,
        "result": r["result"], "r": float(r["r_mult"]) if r["r_mult"] is not None else None,
        "setup": ctx.get("setup"), "reason": ctx.get("reason"),
    }  # fmt: skip


def record_text(rec: dict[str, Any]) -> str:
    v = rec["verdicts"]
    setups = ", ".join(
        f"{b['setup']} {b['trades']} trades {b['total_r']:+.2f}R" for b in rec["by_setup"]
    )
    opened = "; ".join(
        f"{t['symbol']} {t['side']} @ {t['entry']:,.2f} SL {t['stop']:,.2f}"
        f" TP {t['target']:,.2f} ({t['setup']})"
        for t in rec["open"]
    )
    win = round((rec["win_rate"] or 0) * 100)
    out = [
        f"Your paper book (strategy jarvis): {rec['trades']} closed trades, total"
        f" {rec['total_r']:+.2f}R, {rec['avg_r'] or 0:+.2f}R a trade, win rate {win}%,"
        f" profit factor {rec['pf'] or 0:.2f}.",
        "Ready for live by the numbers: " + ("YES" if rec["ready"] else "not yet") + ".",
        *[f"  {'ok' if c['ok'] else 'no'}  {c['text']}" for c in rec["checks"]],
        "By setup: " + (setups or "none yet"),
        "Open: " + (opened or "none"),
        f"Second opinions: {v['text']}",
    ]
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
