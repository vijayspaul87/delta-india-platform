"""OB zones signals for manual trading (chart markers and alerts), and the value area.

The OB zones strategy's own rules (engine/strategies/mtf.py, registry OB_ZONES_7M_DEFAULTS:
4h EMA 50/200 trend, 30m order-block zones, a strong rejection candle, the 3-day value area),
evaluated on `minutes` candles (7 by default: the owner's manual chart). Each signal comes with
its entry (the candle's close), the strategy's stop and two probable targets, 2R and 4R. These
are ideas for placing orders by hand: nothing here trades.

The value area: where price spent 70 % of its time over the last 3 days (30m profile): VAL,
VAH and the POC (the most visited price).
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.strategies.bayes import BayesSettings, compute_bayes
from engine.strategies.data import load_1m
from engine.strategies.mtf import VA_SHARE, VA_STEP, evaluate, zone_at
from engine.strategies.registry import OB_ZONES_7M_DEFAULTS
from engine.strategies.ta import Bar, resample

WARMUP_DAYS = 36  # the 4h EMA 200 needs ~33 days
_CACHE: dict[tuple[str, int], tuple[float, int, dict[str, Any]]] = {}


def value_area_levels(bars: list[Bar]) -> dict[str, float] | None:
    """VAL / VAH / POC of these (30m) bars: TPO count per 0.1 % level, 70 % around the POC."""
    if len(bars) < 40:
        return None
    step = bars[-1].close * VA_STEP
    count: dict[int, int] = {}
    for b in bars:
        for k in range(int(b.low // step), int(b.high // step) + 1):
            count[k] = count.get(k, 0) + 1
    total = sum(count.values())
    poc = max(count, key=lambda k: count[k])
    lo = hi = poc
    acc = count[poc]
    while acc < VA_SHARE * total:
        up, dn = count.get(hi + 1, 0), count.get(lo - 1, 0)
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    return {"val": round(lo * step, 1), "vah": round((hi + 1) * step, 1),
            "poc": round((poc + 0.5) * step, 1)}  # fmt: skip


async def has_mark(pool: Any, symbol: str) -> bool:
    return bool(
        await pool.fetchval(
            "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark"
            " AND ts > now() - interval '1 day' LIMIT 1",
            symbol,
        )
    )


def signals_from(one: list[Bar], minutes: int, days: float) -> dict[str, Any]:
    p = replace(OB_ZONES_7M_DEFAULTS, ltf_minutes=minutes)
    ltf = resample(one, minutes)
    if ltf and ltf[-1].time + minutes * 60 > one[-1].time + 60:
        ltf = ltf[:-1]  # the forming candle: never signal on it
    htf = resample(one, p.htf_minutes)
    zone = resample(one, p.zone_minutes)
    ev = evaluate(ltf, htf, p, zone)
    # the same rules without the value-area filter: setups it removed are shown as near misses
    raw = evaluate(ltf, htf, replace(p, value_area_days=0), zone)
    since = one[-1].time - days * 86400
    zb = compute_bayes(zone, BayesSettings(ob_len=p.ob_len))
    zat = zone_at(ltf, zone, minutes, p.zone_minutes)
    out = []
    for i, (s, near) in enumerate(zip(ev.signals, raw.signals, strict=True)):
        if (s is None and near is None) or ltf[i].time < since:
            continue
        sig = s or near
        assert sig is not None
        r = abs(sig.price - sig.stop)
        k = zat[i]
        ob = (zb.demand if sig.side == 1 else zb.supply)[k] if k >= 0 else None
        close_t = ltf[i].time + minutes * 60
        va = value_area_levels([b for b in zone if b.time + 1800 <= close_t][-144:])
        out.append({
            "time": ltf[i].time, "close_time": ltf[i].time + minutes * 60,
            "side": "buy" if sig.side == 1 else "sell", "entry": round(sig.price, 1),
            "stop": round(sig.stop, 1), "risk_points": round(r, 1),
            "target_2r": round(sig.price + sig.side * 2 * r, 1),
            "target_4r": round(sig.price + sig.side * 4 * r, 1),
            "trend": "up" if ev.htf_trend[i] == 1 else "down" if ev.htf_trend[i] == -1 else "none",
            # "idea": every rule met; "filtered": all but the value area (not traded, no alert)
            "status": "idea" if s is not None else "filtered",
            "why": None if s is not None else "entry outside the 3-day value area",
            # the 30m order block price came back to and was rejected from
            "zone": {"top": round(ob.top, 1), "btm": round(ob.btm, 1), "since": ob.loc}
            if ob else None,
            "value_area_then": va,
        })  # fmt: skip
    z30 = [b for b in zone if b.time + 1800 <= one[-1].time + 60][-144:]
    trend = ev.htf_trend[-1] if ev.htf_trend else 0
    return {
        "minutes": minutes,
        "trend": "up" if trend == 1 else "down" if trend == -1 else "none",
        "value_area": value_area_levels(z30),
        "signals": out,
        "last_bar": ltf[-1].time if ltf else None,
    }


async def ob_signals(
    pool: Any, symbol: str, minutes: int = 7, days: float = 5, *, now: float | None = None
) -> dict[str, Any]:
    """Signals of the last `days` days on `minutes` candles, the 4h trend now and the value
    area. Cached until a new 1m candle is stored (the chart polls; the alert checks)."""
    latest = await pool.fetchval(
        "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'", symbol
    )
    key = (symbol, minutes)
    stamp = int(latest.timestamp()) if latest else 0
    hit = _CACHE.get(key)
    if hit and hit[1] == stamp and time.monotonic() - hit[0] < 600 and hit[2]["days"] >= days:
        return hit[2]
    since = datetime.fromtimestamp(now or time.time(), UTC) - timedelta(days=WARMUP_DAYS + days)
    one = await load_1m(pool, symbol, since, mark=await has_mark(pool, symbol))
    if len(one) < 1440 * 30:
        res: dict[str, Any] = {"minutes": minutes, "trend": "none", "value_area": None,
                               "signals": [], "last_bar": None, "days": days,
                               "note": "needs about 36 days of 1m candles (backfill)"}  # fmt: skip
    else:
        res = {**signals_from(one[:-1], minutes, days), "days": days}  # last 1m is forming
    _CACHE[key] = (time.monotonic(), stamp, res)
    return res
