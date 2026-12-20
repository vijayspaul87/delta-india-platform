"""The "club": the one combination of the platform's own signals that held up when every
signal stream (OB ideas, confluence, reversals, retests, FRVP, smart money 15m / 1h / 4h) was
tested together on 2 years of BTC 1m candles, after fees (PLAN.md, "Clubbed strategy").

Rule (club_pullback): a 30m confluence idea, taken only when
- the 4h trend agrees with it (the last closed 4h candle closed on its side of the EMA 50), and
- the 4h smart money structure last broke the other way (engine/analysis/smc.py).
Together: the trend is intact but price has pulled back far enough to break 4h structure, and
the 30m indicators line up to rejoin the trend there. Entry, stop and the 2R target are the
confluence idea's own.

Everything is known at the idea's close (closed 4h candles only): no look-ahead. It is measured
in the backtest lab and paper-traded; it never places a real order.
"""

from __future__ import annotations

import bisect
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis.smc import analyse, trend_4h
from engine.strategies.ta import Bar, resample

CLUB_DAYS = 45  # 1m history for the live read: 270 4h candles (EMA 50 settled, swings known)
_SIDE = {1: "up", -1: "down", 0: "none"}
_CACHE: dict[str, tuple[float, int, dict[str, Any]]] = {}


def club_ok(side: str, ema: int, structure: int) -> bool:
    """The rule itself: the 4h EMA trend with the idea, the 4h structure against it."""
    d = 1 if side == "buy" else -1
    return ema == d and structure == -d


def club_state(one: list[Bar]) -> Callable[[int], tuple[int, int]]:
    """(4h EMA trend, 4h structure) as known at a time: each +1 up, -1 down, 0 unknown. A 4h
    candle counts once it has closed."""
    trend = trend_4h(one)
    events = analyse(resample(one, 240), 240).events
    known = [int(e["time"]) + 240 * 60 for e in events]
    side = [1 if e["side"] == "up" else -1 for e in events]

    def at(t: int) -> tuple[int, int]:
        i = bisect.bisect_right(known, t) - 1
        return trend(t), (side[i] if i >= 0 else 0)

    return at


def club_filter(one: list[Bar], sigs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The confluence ideas among `sigs` that pass the rule (for the backtest lab)."""
    at = club_state(one)
    return [
        x
        for x in sigs
        if x.get("status") == "confluence" and club_ok(x["side"], *at(int(x["close_time"])))
    ]


async def club_now(pool: Any, symbol: str, *, now: float | None = None) -> dict[str, Any]:
    """The rule's two inputs for `symbol` right now and the side a confluence idea would have to
    be on to qualify (None: neither). Cached until a new 1m candle is stored."""
    from engine.analysis.obsignals import has_mark
    from engine.strategies.data import load_1m

    latest = await pool.fetchval(
        "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'", symbol
    )
    stamp = int(latest.timestamp()) if latest else 0
    hit = _CACHE.get(symbol)
    if hit and hit[1] == stamp and time.monotonic() - hit[0] < 600:
        return hit[2]
    since = datetime.fromtimestamp(now or time.time(), UTC) - timedelta(days=CLUB_DAYS)
    one = await load_1m(pool, symbol, since, mark=await has_mark(pool, symbol))
    one = one[:-1]  # the last 1m candle is forming
    res: dict[str, Any] = {"symbol": symbol, "ema": "none", "structure": "none", "side": None}
    if len(one) < 1440 * 10:
        res["note"] = "needs about 10 days of 1m candles (backfill)"
    else:
        ema, structure = club_state(one)(one[-1].time + 60)
        side = next((s for s in ("buy", "sell") if club_ok(s, ema, structure)), None)
        res = {**res, "ema": _SIDE[ema], "structure": _SIDE[structure], "side": side}
    _CACHE[symbol] = (time.monotonic(), stamp, res)
    return res


def describe(d: dict[str, Any]) -> str:
    """One sentence for Jarvis and the alert: where the rule stands."""
    sym = d["symbol"]
    if d.get("note"):
        return f"{sym}: no club read ({d['note']})."
    head = f"{sym}: 4h trend (EMA 50) {d['ema']}, 4h structure {d['structure']}."
    if d["side"]:
        return (
            f"{head} Deep pullback in the trend: a 30m confluence {d['side'].upper()} idea"
            " now would be a club trade."
        )
    return f"{head} No club setup: it needs the 4h trend one way and the 4h structure the other."
