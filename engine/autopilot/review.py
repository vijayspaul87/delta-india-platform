"""The autopilot's nightly review: it learns from its own journal, one symbol at a time.

1. Playbook: per setup type, its record (trades, R per trade after fees, win rate, profit
   factor). Under MIN_TRADES it is "learning" (still taken, to collect data); then "on" while
   it pays (R per trade > 0) and "off" when it does not (no longer taken by the autopilot; the
   idea's own paper strategy keeps measuring it, Bot -> Ideas).
2. Exits: every closed trade is replayed on its 1m candles with other exit rules (take-profit
   1.5 / 2 / 3 / 4R, break-even on / off, trailing on / off). A variant replaces the current
   one only with enough trades, a clear gain (> MIN_GAIN_R per trade) and a gain in both
   halves of the record (not one lucky week).
3. Readiness for live: every check must pass (READY_CHECKS). Then the owner is told; the
   autopilot itself never goes live (that is the owner's decision, with step-up).

`bash scripts/server.sh autopilot-review` runs it now; the agent runs it every night.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from itertools import product
from typing import Any

from engine.autopilot.data import product_info
from engine.autopilot.policy import fees_r, simulate
from engine.autopilot.profiles import PROFILES, Exits
from engine.common import jsonx

log = logging.getLogger("autopilot.review")

MIN_TRADES = 20  # a setup type is judged after this many closed trades
MIN_EXIT_TRADES = 30  # exits are re-learned after this many
MIN_GAIN_R = 0.05
READY = {"trades": 50, "avg_r": 0.10, "pf": 1.3, "max_dd_r": 10.0, "last": 20}


def stats(rs: list[float]) -> dict[str, Any]:
    """Record of a list of R results (after fees)."""
    n = len(rs)
    if not n:
        return {"trades": 0, "avg_r": None, "win_rate": None, "pf": None, "total_r": 0.0,
                "max_dd_r": 0.0}  # fmt: skip
    wins = [r for r in rs if r > 0]
    loss = -sum(r for r in rs if r < 0)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {
        "trades": n,
        "avg_r": round(sum(rs) / n, 3),
        "win_rate": round(len(wins) / n * 100, 1),
        "pf": round(sum(wins) / loss, 2) if loss > 0 else None,
        "total_r": round(sum(rs), 2),
        "max_dd_r": round(dd, 2),
    }


def halves(rs: list[float]) -> tuple[float, float]:
    """R per trade in the first and the second half of the record (in time order)."""
    if len(rs) < 2:
        return (rs[0] if rs else 0.0), 0.0
    m = len(rs) // 2
    return sum(rs[:m]) / m, sum(rs[m:]) / (len(rs) - m)


def playbook(by_setup: dict[str, list[float]]) -> dict[str, dict[str, Any]]:
    out = {}
    for setup, rs in by_setup.items():
        s = stats(rs)
        if s["trades"] < MIN_TRADES:
            state, why = "learning", f"{s['trades']} of {MIN_TRADES} trades: still collecting"
        elif s["avg_r"] > 0:
            state, why = "on", f"pays {s['avg_r']:+.2f}R a trade over {s['trades']} trades"
        else:
            state, why = "off", f"loses {s['avg_r']:+.2f}R a trade over {s['trades']} trades"
        out[setup] = {**s, "state": state, "reason": why}
    return out


VARIANTS = [
    Exits(tp_r=tp, be_r=be, trail_after_r=tr, trail_atr=1.5)
    for tp, be, tr in product((1.5, 2.0, 3.0, 4.0), (0.0, 1.0), (0.0, 1.5))
]


def choose_exits(
    current: Exits, results: dict[str, list[float]]
) -> tuple[Exits, str, list[dict[str, Any]]]:
    """results: variant key -> R per trade (after fees, time order) for the same trades.
    Returns (exits to use, why, the table of variants)."""
    key = _key(current)
    base = results.get(key, [])
    table = []
    for v in VARIANTS:
        rs = results.get(_key(v), [])
        if rs:
            h1, h2 = halves(rs)
            table.append({**v.as_dict(), "key": _key(v), **stats(rs), "h1": round(h1, 3),
                          "h2": round(h2, 3)})  # fmt: skip
    table.sort(key=lambda r: -(r["avg_r"] or -9))
    n = len(base)
    if n < MIN_EXIT_TRADES or not table:
        return current, f"{n} of {MIN_EXIT_TRADES} trades: keeping the current exits", table
    b = sum(base) / n
    bh1, bh2 = halves(base)
    for row in table:
        if row["key"] == key:
            break
        if row["avg_r"] - b > MIN_GAIN_R and row["h1"] > bh1 and row["h2"] > bh2:
            best = Exits.from_dict(row, current)
            return (
                best,
                (
                    f"{_label(best)} would have made {row['avg_r']:+.2f}R a trade vs"
                    f" {b:+.2f}R now, better in both halves"
                ),
                table,
            )
    return current, f"the current exits ({_label(current)}) are still the best", table


def readiness(rs: list[float]) -> dict[str, Any]:
    """Checks before the owner is told the book could go live (all must pass)."""
    s = stats(rs)
    h1, h2 = halves(rs)
    last = rs[-int(READY["last"]) :]
    checks = [
        ("trades", f"{s['trades']} closed trades (need {READY['trades']})",
         s["trades"] >= READY["trades"]),
        ("avg_r", f"R per trade after fees {s['avg_r'] or 0:+.2f} (need {READY['avg_r']:+.2f})",
         (s["avg_r"] or 0) >= READY["avg_r"]),
        ("pf", f"profit factor {s['pf'] or 0:.2f} (need {READY['pf']})",
         (s["pf"] or 0) >= READY["pf"]),
        ("halves", f"both halves positive ({h1:+.2f}R / {h2:+.2f}R)", h1 > 0 and h2 > 0),
        ("drawdown", f"max drawdown {s['max_dd_r']:.1f}R (max {READY['max_dd_r']:.0f}R)",
         s["max_dd_r"] <= READY["max_dd_r"] and s["trades"] > 0),
        ("recent", f"last {len(last)} trades {sum(last):+.1f}R (must be positive)",
         bool(last) and sum(last) > 0),
    ]  # fmt: skip
    return {
        "ready": all(ok for *_, ok in checks),
        "checks": [{"name": n, "text": t, "ok": ok} for n, t, ok in checks],
        **s,
    }


def _key(e: Exits) -> str:
    return f"tp{e.tp_r:g}-be{e.be_r:g}-tr{e.trail_after_r:g}"


def _label(e: Exits) -> str:
    parts = [f"target {e.tp_r:g}R"]
    parts.append(f"break-even at {e.be_r:g}R" if e.be_r else "no break-even")
    parts.append(f"trail from {e.trail_after_r:g}R" if e.trail_after_r else "no trailing")
    return ", ".join(parts)


async def _bars(pool: Any, symbol: str, start: datetime, minutes: int) -> list[Any]:
    rows = await pool.fetch(
        "SELECT ts, high, low, close FROM candles WHERE symbol = $1 AND resolution = '1m'"
        " AND NOT is_mark AND ts >= $2 AND ts < $3 ORDER BY ts",
        symbol,
        start,
        start + timedelta(minutes=minutes),
    )
    return [(int(r["ts"].timestamp()), float(r["high"]), float(r["low"]), float(r["close"]))
            for r in rows]  # fmt: skip


async def review(pool: Any, symbol: str, *, days: int = 90) -> dict[str, Any]:
    """Review one book and store the result (playbook, exits, readiness)."""
    prof = PROFILES[symbol]
    book = await pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = $1", symbol)
    ex_now = Exits.from_dict(_j(book["exits"]) if book else None, prof.exits)
    taker = (await product_info(pool, symbol))["taker"]
    rows = await pool.fetch(
        "SELECT * FROM bot_trades WHERE strategy = 'autopilot' AND symbol = $1 AND mode = 'paper'"
        " AND closed_at IS NOT NULL AND r_mult IS NOT NULL"
        " AND opened_at > now() - make_interval(days => $2) ORDER BY opened_at",
        symbol,
        days,
    )
    rs = [float(r["r_mult"]) for r in rows]
    by_setup: dict[str, list[float]] = {}
    for r in rows:
        ctx = _j(r["context"]) or {}
        by_setup.setdefault(ctx.get("setup", "?"), []).append(float(r["r_mult"]))
    book_play = playbook(by_setup)
    # replay each trade with every exit variant (fees in R from its own entry and stop)
    sims: dict[str, list[float]] = {}
    hold = max(v.max_hold_min for v in [ex_now, *VARIANTS])
    for r in rows:
        plan = _j(r["plan"]) or {}
        if not plan.get("stop") or not plan.get("entry"):
            continue
        entry, stop0 = float(plan["entry"]), float(plan["stop"])
        start = (r["filled_at"] or r["opened_at"]).replace(second=0, microsecond=0)
        bars = await _bars(pool, symbol, start + timedelta(minutes=1), hold)
        f = fees_r(entry, abs(entry - stop0), taker)
        # the current exits once: a variant with the same key must not count each trade twice
        for v in [ex_now, *(x for x in VARIANTS if _key(x) != _key(ex_now))]:
            v = Exits.from_dict({"max_hold_min": ex_now.max_hold_min}, v)
            res = simulate(r["side"], entry, stop0, float(plan.get("atr") or 0), v, bars,
                           int(start.timestamp()))  # fmt: skip
            if res is not None:
                sims.setdefault(_key(v), []).append(res[1] - f)
    exits, exits_why, table = choose_exits(ex_now, sims)
    ready = readiness(rs)
    report = {
        "symbol": symbol,
        "at": datetime.now(UTC).isoformat(),
        "record": stats(rs),
        "playbook": book_play,
        "exits": exits.as_dict(),
        "exits_why": exits_why,
        "variants": table[:8],
        "ready": ready,
    }
    async with pool.acquire() as con, con.transaction():
        for setup, s in book_play.items():
            await con.execute(
                "INSERT INTO autopilot_playbook (symbol, setup, state, trades, avg_r, win_rate,"
                " pf, reason, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now())"
                " ON CONFLICT (symbol, setup) DO UPDATE SET state = EXCLUDED.state,"
                " trades = EXCLUDED.trades, avg_r = EXCLUDED.avg_r,"
                " win_rate = EXCLUDED.win_rate, pf = EXCLUDED.pf, reason = EXCLUDED.reason,"
                " updated_at = now()",
                symbol, setup, s["state"], s["trades"], s["avg_r"], s["win_rate"], s["pf"],
                s["reason"],
            )  # fmt: skip
        await con.execute(
            "UPDATE autopilot_books SET exits = $2::jsonb, ready = $3::jsonb,"
            " updated_by = 'review', updated_at = now() WHERE symbol = $1",
            symbol,
            jsonx.dumps(exits.as_dict()).decode(),
            jsonx.dumps(ready).decode(),
        )
        await con.execute(
            "INSERT INTO autopilot_reviews (symbol, report) VALUES ($1, $2::jsonb)",
            symbol,
            jsonx.dumps(report).decode(),
        )
    # what past prices teach: key levels, and each pullback setup replayed on the history
    from engine.autopilot import levels, pullback  # here: pullback uses stats() from this module

    lv = await levels.rebuild(pool, symbol)
    report["levels"] = {"count": len(lv), "strong": sum(x.strong for x in lv)}
    report["history"] = await pullback.replay(pool, symbol, exits)
    return report


def _j(v: Any) -> Any:
    return jsonx.loads(v) if isinstance(v, str | bytes) else v


def summary_line(rep: dict[str, Any]) -> str:
    r = rep["record"]
    ready = rep["ready"]
    on = [k for k, v in rep["playbook"].items() if v["state"] == "on"]
    off = [k for k, v in rep["playbook"].items() if v["state"] == "off"]
    avg = f"{r['avg_r']:+.2f}R/trade" if r["avg_r"] is not None else "no trades yet"
    return (
        f"{rep['symbol']}: {r['trades']} trades, {avg}, total {r['total_r']:+.1f}R."
        f" Taking: {', '.join(on) or 'all (learning)'}"
        + (f"; dropped: {', '.join(off)}" if off else "")
        + f". Exits: {rep['exits_why']}."
        + (" READY for live (your decision)." if ready["ready"] else "")
        + _history_text(rep)
    )


def _history_text(rep: dict[str, Any]) -> str:
    parts = []
    for setup, s in (rep.get("history") or {}).items():
        if s.get("trades"):
            parts.append(f"{setup} {s['trades']} trades {s['avg_r']:+.2f}R")
        else:
            parts.append(f"{setup} no trades")
    lv = rep.get("levels")
    out = f" Key levels: {lv['strong']} strong of {lv['count']}." if lv else ""
    return out + (f" History (90 days): {', '.join(parts)}." if parts else "")


async def main(argv: list[str] | None = None) -> int:
    import argparse

    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    ap = argparse.ArgumentParser(description="Autopilot review (read-mostly: playbook, exits)")
    ap.add_argument("--symbols", default=",".join(PROFILES))
    args = ap.parse_args(argv)
    pool = await connect_pool(get_settings().postgres_dsn, max_size=2)
    try:
        for sym in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
            rep = await review(pool, sym)
            print(summary_line(rep))
            for c in rep["ready"]["checks"]:
                print(f"   {'ok ' if c['ok'] else 'no '} {c['text']}")
            for v in rep["variants"][:4]:
                print(f"   exits {v['key']}: {v['avg_r']:+.2f}R/trade over {v['trades']}")
    finally:
        await pool.close()
    return 0


if __name__ == "__main__":
    import asyncio

    raise SystemExit(asyncio.run(main()))
