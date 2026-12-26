"""The shadow account: your own closed trades, run again under fixed rules, beside what you got.

Every rule takes the same entries at the same time and the same size (except where it says so), so
the difference is what your exits and habits cost or earned:

  hands_off  the Risk page's stop-loss and take-profit, nothing touched
  trail      the same, with the Risk page's trailing stop
  wide       a stop four times as far, a quarter of the size, no target, trailing 1R behind once 1R
             ahead (the same dollars at risk; the rule of the bot "Confluence with room")
  calm       your own exits, without trades opened within 30 minutes after a losing one
  with_trend your own exits, without trades opened against the 4h trend

In dollars after estimated fees (no funding, no slippage). Replayed on 1m candles, the stop first
inside a candle; each trade by itself, so replays may overlap. A trade without candles is
left out of every rule. Read-only, no AI."""

from __future__ import annotations

import asyncio
import bisect
import statistics
from datetime import timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.brackets import load_preset
from engine.common.trading.limits import LimitStore
from engine.common.trading.mycard import _products, my_card
from engine.common.trading.pnl import _pnl
from engine.common.trading.trail import candles
from engine.common.trading.whatif import WARMUP, atr_lookup, replay

D = Decimal
HOLD_S = 30 * 86400
CALM = timedelta(minutes=30)
WIDER = 4
MIN_TRADES = 20
SURE_T = 2.0
MAX_TRADES = 300  # the newest ones
NAMES = {
    "hands_off": "Stop and target set, hands off",
    "trail": "Stop and target, with the trailing stop",
    "wide": "4x wider stop, a quarter of the size, trailing",
    "calm": "Your exits, no new trade within 30 minutes of a loss",
    "with_trend": "Your exits, never against the 4h trend",
}


def _verdict(diffs: list[float]) -> str:
    """better / worse only when the difference is unlikely to be luck."""
    n = len(diffs)
    if n < MIN_TRADES:
        return "few"
    sd = statistics.stdev(diffs)
    t = statistics.fmean(diffs) / (sd / n**0.5) if sd else 0.0
    return "better" if t >= SURE_T else "worse" if t <= -SURE_T else "same"


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """`rows`: {"you": net $, rule: net $, ...} per trade, oldest first (0 = the rule skips it)."""
    you = [float(r["you"]) for r in rows]
    out = []
    for k, name in NAMES.items():
        mine = [float(r[k]) for r in rows]
        diffs = [a - b for a, b in zip(mine, you, strict=True)]
        out.append({"rule": k, "name": name, "net": round(sum(mine), 2),
                    "difference": round(sum(diffs), 2), "wins": sum(x > 0 for x in mine),
                    "skipped": sum(1 for r in rows if k in r.get("skip", ())),
                    "verdict": _verdict(diffs)})  # fmt: skip
    return {"trades": len(rows), "net": round(sum(you), 2), "wins": sum(x > 0 for x in you),
            "min_trades": MIN_TRADES, "rules": out}  # fmt: skip


def _net(lots: D, entry: D, exit_: D, d: int, pr: dict[str, Any]) -> D:
    """Dollars after the taker fee both ways."""
    size = lots * D(pr["cv"])
    value: D = size * (1 / entry + 1 / exit_) if pr["inverse"] else size * (entry + exit_)
    gross = _pnl(lots, entry, exit_, d, pr["cv"], pr["inverse"])
    return gross - value * D(pr["taker"])


def rerun(trades: list[dict[str, Any]], data: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per trade that has candles (see `summarise`). Slow: run it in a thread."""
    rows = []
    for t in trades:
        x = data[t["symbol"]]
        lim, atr_at, t0 = x["lim"], x["atr"], int(t["opened_at"].timestamp())
        i = bisect.bisect_left(x["times"], t0 // 60 * 60)
        after = x["bars"][i : bisect.bisect_left(x["times"], t0 + HOLD_S)]
        if not after or after[0].time > t0 + 300:
            continue
        long, entry, size = t["side"] == "long", D(t["entry_price"]), D(t["size"])
        d = 1 if long else -1
        gap = entry * lim.default_stop_pct / 100
        dist, tgt = x["preset"] or (gap, gap * lim.reward_risk)
        room = lim.model_copy(update={"order_trail_be_r": D(0), "order_trail_after_r": D(1),
                                      "order_trail_atr": D(1)})  # fmt: skip
        you = D(t["pnl"]) - D(t["fees"])
        row: dict[str, Any] = {"you": you}
        for k, wider, limits, trail in (("hands_off", 1, lim, False), ("trail", 1, lim, True),
                                        ("wide", WIDER, room, True)):  # fmt: skip
            risk = dist * wider
            target = entry + d * tgt if wider == 1 else (entry * 10 if long else entry / 10)
            at = atr_at if wider == 1 else (lambda _, r=risk: r)
            res = replay(long, entry, entry - d * risk, target, after, at, limits,
                         trail=trail, partial=False)  # fmt: skip
            row[k] = _net(size / wider, entry, res["exit"], d, x["product"])
        soon = any(
            o["closed_at"] <= t["opened_at"] <= o["closed_at"] + CALM
            and D(o["pnl"]) - D(o["fees"]) < 0
            for o in trades
        )
        row["skip"] = [k for k, y in (("calm", soon), ("with_trend", t["trend"] == "against")) if y]
        for k in ("calm", "with_trend"):
            row[k] = D(0) if k in row["skip"] else you
        rows.append(row)
    return rows


async def shadow(pool: Any, days: int = 90) -> dict[str, Any]:
    card = await my_card(pool, days, limit=None)
    trades = sorted(card["trades"], key=lambda t: t["opened_at"])[-MAX_TRADES:]
    prods = await _products(pool)
    data: dict[str, dict[str, Any]] = {}
    for sym in {t["symbol"] for t in trades}:
        first = min(t["opened_at"] for t in trades if t["symbol"] == sym)
        bars = await candles(pool, sym, first - WARMUP)
        lim = await LimitStore(pool).load(sym)
        data[sym] = {
            "bars": bars, "times": [b.time for b in bars], "lim": lim,
            "preset": await load_preset(pool, sym),
            "atr": atr_lookup(bars, lim.order_trail_minutes),
            "product": prods.get(sym) or {"cv": D(1), "inverse": False, "taker": D("0.0005")},
        }  # fmt: skip
    rows = await asyncio.to_thread(rerun, trades, data)
    return {"days": days, "left_out": len(trades) - len(rows), **summarise(rows)}


SAYS = {"few": "too few trades to say", "same": "could be luck", "better": "clearly better",
        "worse": "clearly worse"}  # fmt: skip


def shadow_text(s: dict[str, Any]) -> str:
    if not s["trades"]:
        return f"No closed trades of the owner's own to replay in the last {s['days']} days."
    out = [
        f"Shadow account, last {s['days']} days: {s['trades']} of the owner's own trades,"
        f" {s['wins']} won, ${s['net']:.2f} after estimated fees. The same entries under:"
    ]
    for r in s["rules"]:
        cut = f", {r['skipped']} trades skipped" if r["skipped"] else ""
        out.append(f"- {r['name']}: ${r['net']:.2f} ({r['difference']:+.2f}){cut}:"
                   f" {SAYS[r['verdict']]}")  # fmt: skip
    if s["left_out"]:
        out.append(f"{s['left_out']} trades left out: no candles stored for them.")
    out.append("A replay on past prices, not a promise. Nothing is changed.")
    return "\n".join(out)
