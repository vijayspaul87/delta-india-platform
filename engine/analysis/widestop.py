"""Confluence with room (`confluence_wide`): the 30m confluence idea with a stop four times as far
away, no fixed target, and the stop trailing 1R behind the best price once the trade is 1R ahead.
The same dollars are risked: a wider stop only means a smaller size.

Why (docs/strategies/tuning_2020_2026.md): on a tight stop, fees and noise eat the idea. The width
and the exit were picked on bitcoin 2020 to 2023 and then tested once on February 2025 to December
2026. Good on both, not proven: paper only, beside its parent `confluence`."""

from __future__ import annotations

import bisect
from decimal import Decimal as D
from typing import Any

WIDER = 4
TRAIL_R = 1.0  # starts this far ahead, and follows this far behind
MAX_HOLD_DAYS = 30


def widen(s: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(the idea with its wide stop and no target, the exits bot.paper_exit_trail runs)."""
    if not s.get("entry") or not s.get("stop"):
        return None
    entry = D(str(s["entry"]))
    d = 1 if s["side"] == "buy" else -1
    risk = abs(entry - D(str(s["stop"]))) * WIDER
    stop = entry - d * risk
    if risk <= 0 or stop <= 0:
        return None
    none = entry * 10 if d == 1 else entry / 10  # bot.far_target: a price it cannot reach
    exits = {"stop0": str(stop), "atr": str(risk), "mult": TRAIL_R, "after_r": TRAIL_R, "be_r": 0}
    return {**s, "stop": float(stop), "target_2r": float(none)}, exits


def trades(one: list[Any], sigs: list[dict[str, Any]], info: dict[str, float]) -> list[float]:
    """R per trade on 1m candles for the lab: as paper trades it, taker both ways, GST in, one
    open at a time."""
    times = [b.time for b in one]
    out: list[float] = []
    free = 0
    for x in sigs:
        w = widen(x) if x.get("status", "idea") == "confluence" else None
        if w is None or x["close_time"] < free:
            continue
        entry, stop = float(x["entry"]), float(w[0]["stop"])
        d, risk, best = (1 if x["side"] == "buy" else -1), abs(entry - stop), entry
        i = bisect.bisect_left(times, int(x["close_time"]))
        last = bisect.bisect_left(times, int(x["close_time"]) + MAX_HOLD_DAYS * 86400)
        px = None
        for b in one[i:last]:
            if (b.low <= stop) if d == 1 else (b.high >= stop):
                px, free = stop, b.time + 60
                break
            best = max(best, b.high) if d == 1 else min(best, b.low)
            if (best - entry) * d >= TRAIL_R * risk:
                t = best - d * TRAIL_R * risk
                stop = max(stop, t) if d == 1 else min(stop, t)
        if px is None:
            if last >= len(one):
                break  # still open at the end of the data
            px, free = one[last - 1].close, one[last - 1].time + 60
        fees = (entry + px) * info["taker"] * 1.18
        out.append(round((d * (px - entry) - fees) / risk, 4))
    return out
