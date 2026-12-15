"""Order-flow filters research, run on the server's own (real) data:

    bash scripts/server.sh research            # BTCUSD, last 180 days

Backtests the three strategies with their current settings, then with one extra filter at a
time, and prints one table to compare (R per trade, total R, win rate, drawdown, both halves):

- volume value area: the value area weighted by traded volume (FRVP-style) instead of time
- funding not crowded: no longs when funding is in its top 10 % of the last 30 days, no
  shorts in its bottom 10 %
- OI rising: open interest up over the last 4 hours (new money behind the move); and > 0.5 %
- footprint: in the entry candle, aggressive buyers >= sellers for a long (mirror for a short),
  from the recorded trades (ticks); only where trades were recorded

Each filter row also shows "random": the R per trade of dropping the same number of signals
at random (average of 30 draws). Cutting trades can look better by luck alone; a filter is
worth adding only if it beats random clearly and helps all three strategies in both halves.
Read-only:
nothing is changed, no orders. Needs: 1m candles (backfill), FUNDING: / OI: 5m candles
(scripts/server.sh backfill-flow), ticks (recorded by the market-data agent).
"""

from __future__ import annotations

import argparse
import asyncio
import bisect
import random
import time
from collections.abc import Callable, Sequence
from typing import Any

from engine.backtest.report import stats
from engine.backtest.sim import Costs, sim_config, simulate
from engine.common.config import get_settings
from engine.common.db import connect_pool
from engine.strategies.mtf import Evaluation, MtfParams, Signal, evaluate
from engine.strategies.registry import SCHEMAS
from engine.strategies.ta import Bar, resample

STRATEGIES = ("ob_zones_7m", "mtf_trend", "ob_bands")
Filter = Callable[[int, Signal, int], bool]  # (signal bar close time, signal, ltf seconds)


def volume_value_area(bars: Sequence[Bar], share: float = 0.7) -> tuple[float, float] | None:
    """Value area weighted by volume: each 1m bar's volume spread evenly over the 0.1 %
    levels it touched; the range around the busiest level holding `share` of the volume."""
    if not bars:
        return None
    step = bars[-1].close * 0.001
    vol: dict[int, float] = {}
    for b in bars:
        if not b.volume:
            continue
        lo, hi = int(b.low // step), int(b.high // step)
        each = b.volume / (hi - lo + 1)
        for k in range(lo, hi + 1):
            vol[k] = vol.get(k, 0.0) + each
    if not vol:
        return None
    total = sum(vol.values())
    poc = max(vol, key=lambda k: vol[k])
    lo = hi = poc
    acc = vol[poc]
    while acc < share * total:
        up, dn = vol.get(hi + 1, 0.0), vol.get(lo - 1, 0.0)
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    return lo * step, (hi + 1) * step


def at(times: list[int], values: list[float], t: int) -> float | None:
    """The last value whose 5m candle closed by time t."""
    i = bisect.bisect_right(times, t - 300) - 1
    return values[i] if i >= 0 else None


def percentile(times: list[int], values: list[float], t: int, days: int = 30) -> float | None:
    i = bisect.bisect_right(times, t - 300) - 1
    j = bisect.bisect_left(times, t - days * 86400)
    w = values[j : i + 1]
    if i < 0 or len(w) < 500:
        return None
    v = values[i]
    return sum(1 for x in w if x <= v) / len(w)


async def load(pool: Any, symbol: str, since: int) -> tuple[list[Bar], dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT extract(epoch FROM ts)::bigint AS t, open, high, low, close, volume FROM candles"
        " WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark AND ts >= to_timestamp($2)"
        " ORDER BY ts",
        symbol,
        since,
    )
    one = [
        Bar(int(r["t"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
            float(r["volume"] or 0))
        for r in rows
    ]  # fmt: skip
    series: dict[str, Any] = {}
    for name in ("FUNDING", "OI"):
        rs = await pool.fetch(
            "SELECT extract(epoch FROM ts)::bigint AS t, close FROM candles WHERE symbol = $1"
            " AND resolution = '5m' AND ts >= to_timestamp($2) ORDER BY ts",
            f"{name}:{symbol}",
            since - 31 * 86400,
        )
        series[name] = ([int(r["t"]) for r in rs], [float(r["close"]) for r in rs])
    return one, series


async def footprint(pool: Any, symbol: str, start: int, end: int) -> tuple[float, float] | None:
    """(aggressive buy, aggressive sell) contracts traded in [start, end); None if no trades
    were recorded then. buyer_role 'taker' = the buyer crossed the spread."""
    r = await pool.fetchrow(
        "SELECT count(*) AS n, coalesce(sum(size) FILTER (WHERE buyer_role = 'taker'), 0) AS b,"
        " coalesce(sum(size) FILTER (WHERE buyer_role = 'maker'), 0) AS s FROM ticks"
        " WHERE symbol = $1 AND ts >= to_timestamp($2) AND ts < to_timestamp($3)",
        symbol,
        start,
        end,
    )
    return None if not r or not r["n"] else (float(r["b"]), float(r["s"]))


def run(one: list[Bar], p: MtfParams, ev: Evaluation, sig: list[Signal | None]) -> dict[str, Any]:
    ltf = resample(one, p.ltf_minutes)[:-1]
    res = simulate(ltf, Evaluation(ev.htf_trend, sig, ev.atr), sim_config(p, risk_pct=1.0,
                   costs=Costs(contract_value=0.001)))  # fmt: skip
    a = stats(res.trades, res.start_equity)
    mid = one[len(one) // 2].time
    h1 = stats([t for t in res.trades if t.entry_time < mid], 1e4)
    h2 = stats([t for t in res.trades if t.entry_time >= mid], 1e4)
    return {**a, "h1": h1["avg_r"], "h2": h2["avg_r"]}


def random_baseline(
    one: list[Bar], p: MtfParams, ev: Evaluation, base: list[Signal | None], keep: int
) -> float:
    """Average R per trade when `keep` of the signals in `base` are kept at random."""
    idx = [i for i, s in enumerate(base) if s is not None]
    if not idx or keep >= len(idx):
        return float("nan")
    rng = random.Random(7)  # noqa: S311  (sampling for research, not security)
    out: list[float] = []
    for _ in range(30):
        chosen = set(rng.sample(idx, keep))
        sig = [s if i in chosen else None for i, s in enumerate(base)]
        out.append(float(run(one, p, ev, sig)["avg_r"]))
    return sum(out) / len(out)


def line(name: str, label: str, a: dict[str, Any], note: str = "") -> str:
    return (
        f"{name:12s} {label:30s} n={a['trades']:3d} R/trade={a['avg_r']:+.2f}"
        f" total={a['avg_r'] * a['trades']:+6.1f}R win={a['win_rate']:5.1f}%"
        f" dd={a['max_dd_pct']:5.2f}% halves {a['h1']:+.2f}/{a['h2']:+.2f}{note}"
    )


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--days", type=int, default=180)
    args = ap.parse_args(argv)
    pool = await connect_pool(get_settings().postgres_dsn, max_size=2)
    since = int(time.time()) - args.days * 86400
    one, series = await load(pool, args.symbol, since)
    ft, fv = series["FUNDING"]
    ot, ov = series["OI"]
    days = (one[-1].time - one[0].time) / 86400 if one else 0
    print(f"data: {len(one)} 1m candles ({days:.0f} days, {sum(1 for b in one if b.volume)} with"
          f" volume), funding {len(ft)} x 5m, open interest {len(ot)} x 5m")  # fmt: skip
    if days < 30:
        print("not enough 1m history: run  bash scripts/server.sh backfill-flow  first")
        await pool.close()
        return 1
    one_t = [b.time for b in one]

    def vol_va(t: int, s: Signal, span: int) -> bool:
        j = bisect.bisect_right(one_t, t - 60)
        va = volume_value_area(one[max(0, j - 3 * 1440) : j])
        return va is not None and va[0] <= s.price <= va[1]

    def funding_ok(t: int, s: Signal, span: int) -> bool:
        q = percentile(ft, fv, t)
        return q is None or not ((s.side == 1 and q > 0.9) or (s.side == -1 and q < 0.1))

    def oi_up(limit: float) -> Filter:
        def f(t: int, s: Signal, span: int) -> bool:
            now, before = at(ot, ov, t), at(ot, ov, t - 4 * 3600)
            return bool(now and before) and (now / before - 1) > limit  # type: ignore[operator]

        return f

    for name in STRATEGIES:
        p = MtfParams.from_params({**SCHEMAS[name][1], "symbol": args.symbol})
        ltf = resample(one, p.ltf_minutes)[:-1]
        htf = resample(one, p.htf_minutes)
        zone = resample(one, p.zone_minutes) if p.zone_minutes else None
        ev = evaluate(ltf, htf, p, zone)
        span = p.ltf_minutes * 60
        print(line(name, "now (time value area)", run(one, p, ev, list(ev.signals))))
        raw = evaluate(ltf, htf, MtfParams.from_params({**p.__dict__, "value_area_days": 0}), zone)
        no_va = list(raw.signals)
        print(line(name, "no value area", run(one, p, raw, no_va)))
        sig = [s if s is None or vol_va(ltf[i].time + span, s, span) else None
               for i, s in enumerate(no_va)]  # fmt: skip
        print(line(name, "volume value area instead", run(one, p, raw, sig)))
        filters: list[tuple[str, Filter]] = [
            ("+ funding not crowded", funding_ok),
            ("+ OI rising 4h", oi_up(0.0)),
            ("+ OI rising 4h > 0.5 %", oi_up(0.005)),
        ]
        base = list(ev.signals)
        for label, f in filters:
            sig = [s if s is None or f(ltf[i].time + span, s, span) else None
                   for i, s in enumerate(base)]  # fmt: skip
            rb = random_baseline(one, p, ev, base, sum(1 for s in sig if s is not None))
            print(line(name, label, run(one, p, ev, sig), f"  random {rb:+.2f}"))
        # footprint: aggressors in the entry candle, only where trades were recorded
        sig, seen = [], 0
        for i, s in enumerate(ev.signals):
            if s is not None:
                fp = await footprint(pool, args.symbol, ltf[i].time, ltf[i].time + span)
                if fp is not None:
                    seen += 1
                    buy, sell = fp
                    if (buy < sell) if s.side == 1 else (sell < buy):
                        s = None
            sig.append(s)
        print(line(name, "+ footprint with us", run(one, p, ev, sig),
                   f"  (trades recorded for {seen} signals)"))  # fmt: skip
    await pool.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
