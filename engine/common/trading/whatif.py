"""What the app would have done with a trade you ran by hand.

Takes your own closed trades (from the fills the platform records, also for orders placed on
Delta's own site) and replays each on the stored 1m candles under the app's rules, with the
settings on the Risk page as they are now:

  A  stop-loss and take-profit only (what the position guard adds: the per-symbol points
     table, else default_stop_pct and reward_risk, from your entry);
  B  A plus the trailing stop (break-even at +order_trail_be_r R, then order_trail_atr x ATR
     behind the best price);
  C  B plus part profit (order_partial_pct % closed at +order_partial_r R).

Inside one candle the stop is checked before the target (the cautious order), exits are at the
stop / target price (no slippage), and the result is gross, like the realized PnL it is
compared with. It reads only; nothing is placed or changed.
"""

from __future__ import annotations

import bisect
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common.trading.brackets import load_preset
from engine.common.trading.limits import LimitStore, RiskLimits
from engine.common.trading.mycard import _products
from engine.common.trading.pnl import _pnl, closed_positions
from engine.common.trading.report import as_ist, is_own
from engine.common.trading.trail import candles, order_trail_stop
from engine.strategies.ta import Bar, atr, resample

D = Decimal
MAX_HOLD = timedelta(days=5)  # a replay still open after this is reported as "still open"
WARMUP = timedelta(hours=60)  # candles before the entry, for the ATR


def atr_lookup(bars: list[Bar], minutes: int) -> Any:
    """ATR(14) of the last `minutes` candle closed by a given second (None before 15 bars)."""
    big = resample(bars, minutes)
    vals = atr(big, 14)
    ends = [b.time + minutes * 60 for b in big]

    def at(t: int) -> D | None:
        i = bisect.bisect_right(ends, t) - 1
        if i < 14:
            return None
        v = vals[i]
        return D(str(round(v, 8))) if v == v else None

    return at


def replay(
    long: bool,
    entry: D,
    stop0: D,
    target: D,
    bars: list[Bar],
    atr_at: Any,
    lim: RiskLimits,
    *,
    trail: bool,
    partial: bool,
) -> dict[str, Any]:
    """One trade from its entry over `bars` (1m, from the entry on). Returns the exit (price,
    time, why), the part-profit price if taken, and the best price seen."""
    d = 1 if long else -1
    r = abs(entry - stop0)
    stop, why_stop, best = stop0, "stop-loss", entry
    part: D | None = None
    for b in bars:
        hi, lo = D(str(b.high)), D(str(b.low))
        if (lo <= stop) if long else (hi >= stop):
            return {"exit": stop, "at": b.time, "why": why_stop, "part": part, "best": best}
        if (hi >= target) if long else (lo <= target):
            return {"exit": target, "at": b.time, "why": "take-profit", "part": part,
                    "best": target}  # fmt: skip
        best = max(best, hi) if long else min(best, lo)
        if partial and part is None and (best - entry) * d >= lim.order_partial_r * r:
            part = entry + d * lim.order_partial_r * r
        if trail:
            new = order_trail_stop(long, entry, stop0, best, stop, atr_at(b.time + 60), lim)
            if new:
                stop, why_stop = new[0], f"{new[1]} stop"
    last = D(str(bars[-1].close)) if bars else entry
    return {"exit": last, "at": bars[-1].time if bars else None, "why": "still open",
            "part": part, "best": best}  # fmt: skip


def _ist(t: int) -> str:
    return as_ist(datetime.fromtimestamp(t, UTC))


def _usd(res: dict[str, Any], long: bool, entry: D, size: D, cv: D, inverse: bool,
         pct: D) -> D:  # fmt: skip
    d = 1 if long else -1
    cut = size * pct / 100 if res["part"] is not None else D(0)
    out = _pnl(size - cut, entry, res["exit"], d, cv, inverse)
    if cut:
        out += _pnl(cut, entry, res["part"], d, cv, inverse)
    return out


async def what_if(
    pool: Any, n: int = 3, symbol: str | None = None, days: int = 30
) -> list[dict[str, Any]]:
    """Your last `n` own closed trades (bots left out), each replayed under the app's rules."""
    since = datetime.now(UTC) - timedelta(days=days)
    fills = await pool.fetch(
        "SELECT symbol, side, size, price, ts, origin, client_order_id, order_id, role"
        " FROM fills ORDER BY ts, fill_id"
    )
    prods = await _products(pool)
    cvs = {s: (p["cv"], p["inverse"]) for s, p in prods.items()}
    trips = [
        cp for cp in closed_positions([dict(f) for f in fills], cvs)
        if cp.closed_at >= since and is_own(cp.origin) and (not symbol or cp.symbol == symbol)
    ]  # fmt: skip
    out = []
    for cp in sorted(trips, key=lambda c: c.closed_at, reverse=True)[:n]:
        lim = await LimitStore(pool).load(cp.symbol)
        cv, inverse = cvs.get(cp.symbol, (D(1), False))
        long, entry = cp.direction > 0, D(cp.entry_price)
        preset = await load_preset(pool, cp.symbol)
        dist, tgt = preset or (
            entry * lim.default_stop_pct / 100,
            entry * lim.default_stop_pct / 100 * lim.reward_risk,
        )
        d = 1 if long else -1
        stop0, target = entry - d * dist, entry + d * tgt
        all_bars = await candles(pool, cp.symbol, cp.opened_at - WARMUP)
        t0 = int(cp.opened_at.timestamp()) // 60 * 60
        t_end = int((cp.opened_at + MAX_HOLD).timestamp())
        after = [b for b in all_bars if t0 <= b.time < t_end]
        held = [b for b in after if b.time <= int(cp.closed_at.timestamp())]
        row: dict[str, Any] = {
            "symbol": cp.symbol, "side": "long" if long else "short", "size": cp.size,
            "origin": cp.origin or "external", "opened": as_ist(cp.opened_at),
            "closed": as_ist(cp.closed_at), "entry": entry, "exit": D(cp.exit_price),
            "pnl": cp.realized_pnl, "stop": stop0, "target": target,
            "stop_points": dist, "candles": len(after),
        }  # fmt: skip
        if held:
            worst = min(D(str(b.low)) for b in held) if long else max(D(str(b.high)) for b in held)
            best = max(D(str(b.high)) for b in held) if long else min(D(str(b.low)) for b in held)
            spike = max(held, key=lambda b: b.high - b.low)
            row |= {
                "worst": worst, "best": best,
                "worst_r": round((worst - entry) * d / dist, 2),
                "best_r": round((best - entry) * d / dist, 2),
                "spike": {"at": _ist(spike.time),
                          "range": D(str(round(spike.high - spike.low, 8))),
                          "up": spike.close >= spike.open},
            }  # fmt: skip
        if after:
            atr_at = atr_lookup(all_bars, lim.order_trail_minutes)
            plans = {}
            for name, tr, pa in (("A", False, False), ("B", True, False), ("C", True, True)):
                res = replay(long, entry, stop0, target, after, atr_at, lim, trail=tr, partial=pa)
                usd = _usd(res, long, entry, D(cp.size), cv, inverse, lim.order_partial_pct)
                plans[name] = {
                    "exit": res["exit"], "why": res["why"], "pnl": usd,
                    "at": None if res["at"] is None else _ist(res["at"] + 60),
                    "part": res["part"], "better_by": usd - cp.realized_pnl,
                }  # fmt: skip
            row["plans"] = plans
        out.append(row)
    return out


PLAN_NAMES = {
    "A": "stop-loss + take-profit only",
    "B": "with the trailing stop",
    "C": "trailing stop + part profit",
}


def what_if_text(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No closed trades of the owner's own in that period."
    out = []
    for r in rows:
        where = "on Delta itself" if r["origin"] == "external" else f"via {r['origin']}"
        out.append(
            f"{r['symbol']} {r['side']} {r['size']:g} lots, opened {where} {r['opened']} IST @"
            f" {r['entry']:g}, closed {r['closed']} @ {r['exit']:g}: actual ${r['pnl']:.2f}."
        )
        if "worst" in r:
            sp = r["spike"]
            out.append(
                f"  While open: worst {r['worst']:g} ({r['worst_r']}R), best {r['best']:g}"
                f" ({r['best_r']}R); biggest 1-minute move {sp['range']:g} points"
                f" {'up' if sp['up'] else 'down'} at {sp['at']}."
            )
        if "plans" not in r:
            out.append("  No 1m candles stored for that time: cannot replay it.")
            continue
        out.append(
            f"  The app's levels from your Risk page: stop {r['stop']:g}"
            f" ({r['stop_points']:g} points = 1R), target {r['target']:g}."
        )
        for k, p in r["plans"].items():
            part = f", part taken at {p['part']:g}" if p["part"] is not None else ""
            diff = p["better_by"]
            verdict = (
                f"${abs(diff):.2f} {'better' if diff > 0 else 'worse'} than you did"
                if diff else "the same as you did"
            )  # fmt: skip
            out.append(
                f"  {k} ({PLAN_NAMES[k]}): out at {p['exit']:g} by {p['why']} {p['at'] or ''}"
                f"{part}: ${p['pnl']:.2f}, {verdict}."
            )
    out.append(
        "Replay on stored 1m candles, stop checked before target inside a candle, no slippage,"
        " gross of fees. Settings as on the Risk page now."
    )
    return "\n".join(out)
