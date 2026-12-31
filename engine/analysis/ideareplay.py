"""What the ideas nobody took would have made.

Most idea alerts (confluence, near misses, reversals, retests, false breaks, FRVP) are alerts only.
Each one has an entry, a stop and a 2R target, so it can be replayed on the 1m candles after it:
in at the alert's price, out at the stop, at the target, or at the price HOLD_HOURS later. Fees are
the paper book's (taker in, taker at the stop, maker at the target), dollars at the size paper
trades are shown at. A minute that touches both levels counts as the stop.

The setups agent replays them (`resolve`, a few at a time, newest first; a running one again and
again until it ends) into idea_results. `board` adds up the ones no paper bot took, by type and by
the 4h trend. Kinder than real life: no slippage, and every alert is assumed to be acted on at
once. The ideas overlap, so there is also the sum with one trade per symbol at a time.

Each is also replayed "with room", as the paper bot Confluence with room trades (widestop.py): the
stop 4x as far away at a quarter of the size, trailing 1R behind from +1R. Moving a tight stop to
the entry, or taking part profit, did not help on two years (docs/strategies/exits_2026-12.md);
room did, because the fees are a smaller part of the risk.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.analysis import widestop
from engine.common.trading.products import product_info
from engine.strategies.registry import WIDE_STRATEGY

D = Decimal
HOLD_HOURS = 48  # as the alerts' own grading (verdict.GRADE_HOURS)
BACK_DAYS = 90  # how far back old ideas are replayed
ROOM_EVERY = timedelta(hours=1)  # a finished idea still running with room: replayed this often
AHEAD_R = 1.0  # stopped after being at least this far ahead: "gave it back"
MIN_IDEAS = 20  # fewer finished than this: too early to judge
# idea alert kind -> the name of the idea type (once the paper strategy that measured it)
IDEA_KINDS = {
    "signal.confluence": "confluence",
    "signal.near": "missed_near",
    "signal.reversal": "missed_reversal",
    "signal.retest": "missed_retest",
    "signal.failed": "missed_failed",
    "signal.frvp": "frvp_poc",
}
LABELS = {
    "all": "All missed ideas",
    "confluence": "Confluence",
    "confluence_strong": "PROBABLE (best confluence)",
    "missed_near": "Near miss",
    "missed_reversal": "Reversal",
    "missed_retest": "Retest",
    "missed_failed": "False break",
    "frvp_poc": "FRVP POC",
    "with_trend": "With the 4h trend",
    "against_trend": "Against the 4h trend",
}
DONE = ("target", "stop", "time")


def walk(
    side: str, entry: float, stop: float, target: float, bars: list[Any], over: bool
) -> dict[str, Any] | None:
    """How the idea went on its candles: {outcome, price, at, best} (best in points). `over`: its
    window has ended. None when the levels make no sense (nothing to replay)."""
    d = 1 if side == "buy" else -1
    if (entry - stop) * d <= 0 or (target - entry) * d <= 0:
        return None
    if not bars:
        return {"outcome": "no_data" if over else "open", "price": None, "at": None, "best": None}
    best = 0.0
    for b in bars:
        hi, lo = float(b["high"]), float(b["low"])
        if (lo <= stop) if d > 0 else (hi >= stop):  # first: which came first is not known
            return {"outcome": "stop", "price": stop, "at": b["ts"], "best": best}
        best = max(best, (hi - entry) if d > 0 else (entry - lo))
        if (hi >= target) if d > 0 else (lo <= target):
            return {"outcome": "target", "price": target, "at": b["ts"], "best": best}
    last = bars[-1]
    return {"outcome": "time" if over else "open", "price": float(last["close"]),
            "at": last["ts"], "best": best}  # fmt: skip


def walk_room(side: str, entry: float, stop: float, bars: list[Any],
              over: bool) -> dict[str, Any] | None:  # fmt: skip
    """The same idea with room: {outcome, price, stop} (its first, wider stop). A minute's best
    price moves the stop from the next minute on, as in the paper book."""
    w = widestop.widen({"side": side, "entry": entry, "stop": stop})
    if w is None:
        return None
    first = cur = float(w[0]["stop"])
    d = 1 if side == "buy" else -1
    trail, best = abs(entry - first) * widestop.TRAIL_R, entry
    if not bars:
        return {"outcome": "no_data" if over else "open", "price": None, "stop": first}
    for b in bars:
        hi, lo = float(b["high"]), float(b["low"])
        if (lo <= cur) if d > 0 else (hi >= cur):
            return {"outcome": "stop" if cur == first else "trail", "price": cur, "stop": first}
        best = max(best, hi) if d > 0 else min(best, lo)
        if (best - entry) * d >= trail:
            cur = max(cur, best - trail) if d > 0 else min(cur, best + trail)
    return {"outcome": "time" if over else "open", "price": float(bars[-1]["close"]),
            "stop": first}  # fmt: skip


async def resolve(pool: Any, now: datetime | None = None, limit: int = 100) -> int:
    """Replay the ideas without a final result. Returns how many were replayed."""
    from engine.agents.setups.bot import trade_pnl  # here: the agent imports the analysis modules
    from engine.analysis.marketjournal import _bars

    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT a.id, a.ts, a.payload FROM alert_log a"
        " LEFT JOIN idea_results x ON x.alert_id = a.id"
        " WHERE a.kind = ANY($1::text[]) AND a.ts > $2 AND a.ts <= $3"
        " AND a.payload->>'stop' IS NOT NULL AND a.payload->>'target_2r' IS NOT NULL"
        " AND a.payload->>'entry' IS NOT NULL AND (x.alert_id IS NULL OR x.outcome = 'open'"
        "  OR x.room_outcome IS NULL OR (x.room_outcome = 'open' AND x.checked_at <= $5))"
        # never replayed first, then the longest ago: running ones must not keep the old ones out
        " ORDER BY x.checked_at NULLS FIRST, a.ts DESC LIMIT $4",
        list(IDEA_KINDS), now - timedelta(days=BACK_DAYS), now, limit, now - ROOM_EVERY,
    )  # fmt: skip
    info: dict[str, tuple[dict[str, float], int]] = {}
    n = 0
    for r in rows:
        p = _json(r["payload"])
        sym, side = str(p.get("symbol")), str(p.get("side"))
        entry, stop, target = (float(p[k]) for k in ("entry", "stop", "target_2r"))
        end = r["ts"] + timedelta(hours=HOLD_HOURS)
        room_end = r["ts"] + timedelta(days=widestop.MAX_HOLD_DAYS)
        bars = await _bars(pool, sym, r["ts"], min(now, room_end))
        w = walk(side, entry, stop, target, [b for b in bars if b["ts"] < end], now >= end)
        room = None if w is None else walk_room(side, entry, stop, bars, now >= room_end)
        if w is None:
            w = {"outcome": "no_data", "price": None, "at": None, "best": None}
        if sym not in info:
            i = await product_info(pool, sym)
            lots = await pool.fetchval("SELECT shown_lots($1, $2)", sym, D(str(i["cv"])))
            info[sym] = (i, lots)
        i, lots = info[sym]
        pnl = res = best = None
        if w["price"] is not None:
            pnl, _ = trade_pnl(
                side, D(str(entry)), D(str(w["price"])), lots, D(str(i["cv"])), D(str(i["maker"])),
                D(str(i["taker"])), "tp" if w["outcome"] == "target" else "sl",
            )  # fmt: skip
            risk = abs(entry - stop)
            res = round(float(pnl) / (risk * lots * i["cv"]), 3)
            best = round(w["best"] / risk, 2)
        room_r = room_usd = None
        if room is not None and room["price"] is not None:
            full, _ = trade_pnl(
                side, D(str(entry)), D(str(room["price"])), lots, D(str(i["cv"])),
                D(str(i["maker"])), D(str(i["taker"])), "sl",
            )  # fmt: skip
            room_usd = round(full / widestop.WIDER, 2)
            room_r = round(float(full) / (abs(entry - room["stop"]) * lots * i["cv"]), 3)
        await pool.execute(
            "INSERT INTO idea_results (alert_id, outcome, exit_price, exit_at, r, best_r, pnl_usd,"
            " checked_at, room_outcome, room_r, room_usd)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) ON CONFLICT (alert_id)"
            " DO UPDATE SET outcome = $2, exit_price = $3, exit_at = $4, r = $5, best_r = $6,"
            " pnl_usd = $7, checked_at = $8, room_outcome = $9, room_r = $10, room_usd = $11",
            r["id"], w["outcome"], None if w["price"] is None else D(str(w["price"])), w["at"],
            res, best, pnl, now, room["outcome"] if room else "no_data", room_r, room_usd,
        )  # fmt: skip
        n += 1
    return n


def _json(v: Any) -> dict[str, Any]:
    v = json.loads(v) if isinstance(v, str) else v
    return v if isinstance(v, dict) else {}


async def ideas(pool: Any, days: int, kinds: list[str] | None = None) -> list[dict[str, Any]]:
    """The idea alerts, newest first, each with the paper trade a bot made of it (its own type's
    old one, or Confluence with room's), or what it would have made."""
    rows = await pool.fetch(
        "SELECT a.ts, a.kind, a.payload, t.strategy, t.result, t.pnl_usd, t.risk_usd,"
        " t.exit_price, x.outcome, x.exit_price AS w_exit, x.exit_at, x.r, x.best_r,"
        " x.pnl_usd AS w_pnl, x.room_outcome, x.room_r, x.room_usd FROM alert_log a"
        " LEFT JOIN idea_results x ON x.alert_id = a.id"
        " LEFT JOIN LATERAL (SELECT * FROM bot_trades_shown b WHERE b.mode = 'paper'"
        "  AND b.setup_id IN (($2::jsonb->>a.kind) || ':' || (a.payload->>'symbol') || ':'"
        "    || split_part(a.payload->>'id', ':', 3),"
        "   CASE WHEN a.kind = 'signal.confluence'"
        "    THEN $4::text || ':' || (a.payload->>'symbol') || ':'"
        "    || split_part(a.payload->>'id', ':', 3) END)"
        "  AND b.result IS DISTINCT FROM 'refused' ORDER BY b.strategy LIMIT 1) t ON true"
        " WHERE a.kind = ANY($3::text[]) AND a.ts > now() - make_interval(days => $1)"
        " ORDER BY a.ts DESC, a.id DESC",
        days, json.dumps(IDEA_KINDS), kinds or list(IDEA_KINDS), WIDE_STRATEGY,
    )  # fmt: skip
    out = []
    for r in rows:
        p = _json(r["payload"])
        pnl, risk = r["pnl_usd"], r["risk_usd"]
        out.append({
            "ts": r["ts"], "type": IDEA_KINDS[r["kind"]], "symbol": p.get("symbol"),
            "side": p.get("side"), "score": p.get("score"), "max": p.get("max"),
            "strong": bool(p.get("strong")), "entry": p.get("entry"), "stop": p.get("stop"),
            "target_2r": p.get("target_2r"), "trend": p.get("trend"), "why": p.get("why"),
            # the same call as a stronger or earlier alert: never a trade of its own
            "merged": p.get("merged"),
            "paper": None if risk is None else {
                "result": r["result"] or "open", "strategy": r["strategy"], "pnl_usd": pnl,
                "r": round(float(pnl) / float(risk), 2) if pnl is not None and risk else None,
                "exit_price": r["exit_price"],
            },
            "would": None if r["outcome"] is None else {
                "outcome": r["outcome"], "r": r["r"], "best_r": r["best_r"],
                "pnl_usd": r["w_pnl"], "exit_price": r["w_exit"], "exit_at": r["exit_at"],
                "room": None if r["room_r"] is None else {
                    "outcome": r["room_outcome"], "r": r["room_r"], "pnl_usd": r["room_usd"]},
            },
        })  # fmt: skip
    return out


def missed(i: dict[str, Any]) -> bool:
    return i["paper"] is None and not i["merged"]


def _trend(i: dict[str, Any]) -> str | None:
    if i["trend"] not in ("up", "down"):
        return None
    return "with_trend" if (i["trend"] == "up") == (i["side"] == "buy") else "against_trend"


def compare(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The same ideas both ways. Running ones count at the price now: with room a trade lasts
    longer, so leaving them out would count its quick losers only."""
    both = [i["would"] for i in rows if i["would"] and i["would"]["r"] is not None
            and i["would"].get("room")]  # fmt: skip
    return {
        "ideas": len(both),
        "running": sum(1 for w in both if w["room"]["outcome"] == "open"),
        "won": sum(1 for w in both if w["room"]["r"] > 0),
        "total_r": round(sum(w["room"]["r"] for w in both), 2),
        "pnl_usd": round(sum(float(w["room"]["pnl_usd"]) for w in both), 2),
        "tight_r": round(sum(w["r"] for w in both), 2),
        "tight_usd": round(sum(float(w["pnl_usd"]) for w in both), 2),
    }


def add_up(key: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    done = [i for i in rows if i["would"] and i["would"]["outcome"] in DONE]
    n = len(done)
    r = sum(i["would"]["r"] for i in done)
    if n < MIN_IDEAS:
        word = "early"
    else:  # near zero is neither: fees and luck decide it
        word = "paid" if r / n > 0.1 else "lost" if r / n < -0.1 else "even"
    return {
        "key": key, "label": LABELS[key], "ideas": len(rows), "closed": n,
        "open": sum(1 for i in rows if i["would"] and i["would"]["outcome"] == "open"),
        "target": sum(1 for i in done if i["would"]["outcome"] == "target"),
        "stop": sum(1 for i in done if i["would"]["outcome"] == "stop"),
        "won": sum(1 for i in done if i["would"]["r"] > 0),
        "total_r": round(r, 2), "avg_r": round(r / n, 2) if n else None,
        "pnl_usd": round(sum(float(i["would"]["pnl_usd"]) for i in done), 2), "verdict": word,
        # stopped, after being 1R or more ahead
        "gave_back": sum(1 for i in done if i["would"]["outcome"] == "stop"
                         and (i["would"]["best_r"] or 0) >= AHEAD_R),
        "room": compare(rows),
    }  # fmt: skip


def one_at_a_time(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The finished ideas you could really have held: one trade per symbol at a time, the first
    alert first."""
    busy: dict[str, datetime] = {}
    n, r, usd = 0, 0.0, 0.0
    for i in sorted(rows, key=lambda x: x["ts"]):
        w = i["would"]
        if not w or w["outcome"] not in (*DONE, "open"):
            continue
        if i["symbol"] in busy and i["ts"] < busy[i["symbol"]]:
            continue
        running = w["outcome"] == "open"
        busy[i["symbol"]] = datetime.max.replace(tzinfo=UTC) if running else w["exit_at"]
        if not running:
            n, r, usd = n + 1, r + w["r"], usd + float(w["pnl_usd"])
    return {"trades": n, "total_r": round(r, 2), "pnl_usd": round(usd, 2)}


def summary(all_ideas: list[dict[str, Any]], days: int) -> dict[str, Any]:
    rows = [i for i in all_ideas if missed(i)]
    groups = {k: [i for i in rows if i["type"] == k] for k in IDEA_KINDS.values()}
    groups["confluence_strong"] = [i for i in groups["confluence"] if i["strong"]]
    for k in ("with_trend", "against_trend"):
        groups[k] = [i for i in rows if _trend(i) == k]
    return {
        "days": days,
        "min_ideas": MIN_IDEAS,
        "hold_hours": HOLD_HOURS,
        "total": add_up("all", rows),
        "groups": [add_up(k, groups[k]) for k in LABELS if k != "all" and groups.get(k)],
        "one_at_a_time": one_at_a_time(rows),
    }


async def board(pool: Any, days: int = 14) -> dict[str, Any]:
    return summary(await ideas(pool, days), days)


WORDS = {"early": f"too early to judge (under {MIN_IDEAS})", "paid": "taking them would have paid",
         "lost": "skipping them saved money", "even": "about even after fees"}  # fmt: skip


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    t = b["total"]
    if not t["ideas"]:
        return f"No missed ideas in the last {b['days']} days."

    def line(g: dict[str, Any]) -> str:
        if not g["closed"]:
            return f"- {g['label']}: {g['ideas']} ideas, none finished yet"
        return (
            f"- {g['label']}: {g['closed']} finished of {g['ideas']}, {g['target']} hit 2R,"
            f" {g['stop']} stopped, {g['total_r']:+.2f}R ({g['avg_r']:+.2f}R each,"
            f" ${g['pnl_usd']:+,.2f}): {WORDS[g['verdict']]}"
        )

    o, m = b["one_at_a_time"], t["room"]
    return "\n".join([
        f"Ideas nobody took, last {b['days']} days, replayed on 1m candles after fees (stop, 2R or"
        f" {b['hold_hours']} h; dollars at 1,000 lots of BTC, 10,000 of gold):",
        line(t), *(line(g) for g in b["groups"]),
        f"One trade per symbol at a time: {o['trades']} trades, {o['total_r']:+.2f}R"
        f" (${o['pnl_usd']:+,.2f}).",
        f"Stopped after being {AHEAD_R:g}R or more ahead: {t['gave_back']} of {t['stop']} stops"
        " (about 1 in 4 is normal for a 2R target).",
        f"The same {m['ideas']} ideas with room (stop {widestop.WIDER}x as far, a quarter of the"
        f" size, trailing {widestop.TRAIL_R:g}R behind from +1R; {m['running']} still running, at"
        f" the price now): {m['total_r']:+.2f}R (${m['pnl_usd']:+,.2f}) against"
        f" {m['tight_r']:+.2f}R (${m['tight_usd']:+,.2f}) with the alert's own stop and target.",
        "Kinder than real life: no slippage, every alert acted on at once. Past results, no proof"
        " of an edge.",
    ])  # fmt: skip
