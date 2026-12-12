"""Stop-loss and take-profit prices from the owner's defaults (Risk page): the stop at
`stop_pct` % from the entry, or a given stop; the take-profit `reward_risk` times the stop
distance on the other side (1:2 -> reward_risk 2). A per-symbol preset in points (Risk page
table, bracket_presets) overrides both."""

from __future__ import annotations

import itertools
from decimal import ROUND_HALF_UP, Decimal
from typing import Any


def _round(price: Decimal, tick: Decimal | None) -> Decimal:
    if not tick or tick <= 0:
        return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return (price / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick


def bracket_prices(
    side: str,
    entry: Decimal,
    *,
    stop_pct: Decimal,
    reward_risk: Decimal,
    tick: Decimal | None = None,
    stop: Decimal | None = None,
    preset: tuple[Decimal, Decimal] | None = None,
) -> tuple[Decimal, Decimal]:
    """(stop-loss, take-profit) for a buy (long) or sell (short) entering at `entry`.

    `preset` = (stop points, target points) from the Risk page table overrides the % / R:R;
    a stop given explicitly keeps its distance and the take-profit follows the R:R."""
    long = side == "buy"
    if stop is not None:
        dist = abs(entry - stop)
        target = dist * reward_risk
    elif preset is not None:
        dist, target = preset
    else:
        dist = entry * stop_pct / 100
        target = dist * reward_risk
    sl = stop if stop is not None else (entry - dist if long else entry + dist)
    tp = entry + target if long else entry - target
    return _round(sl, tick), _round(tp, tick)


async def load_preset(pool: Any, symbol: str) -> tuple[Decimal, Decimal] | None:
    """(stop points, target points) from the Risk page's per-symbol table, if set."""
    r = await pool.fetchrow(
        "SELECT stop_points, target_points FROM bracket_presets WHERE symbol = $1", symbol
    )
    return (Decimal(r["stop_points"]), Decimal(r["target_points"])) if r else None


async def suggest_preset(
    pool: Any, symbol: str, reward_risk: Decimal, tick: Decimal | None = None
) -> dict[str, Any] | None:
    """A data-based suggestion: SL = 1.5 x ATR(14) of 15m candles (the last ~2 days), TP =
    SL x R:R, both in price points rounded to the tick; with the price and stop %."""
    rows = await pool.fetch(
        "SELECT high, low, close FROM candles WHERE symbol = $1 AND resolution = '15m'"
        " AND NOT is_mark ORDER BY ts DESC LIMIT 200",
        symbol,
    )
    if len(rows) < 30:
        return None
    rows = list(reversed(rows))
    trs = [
        max(r["high"] - r["low"], abs(r["high"] - p["close"]), abs(r["low"] - p["close"]))
        for p, r in itertools.pairwise(rows)
    ]
    a = Decimal(trs[0])
    for tr in trs[1:]:  # Wilder's RMA, 14
        a = (a * 13 + Decimal(tr)) / 14
    price = Decimal(rows[-1]["close"])
    stop = _round(a * Decimal("1.5"), tick)
    if stop <= 0:
        return None
    return {
        "symbol": symbol,
        "price": price,
        "atr_15m": _round(a, tick),
        "stop_points": stop,
        "target_points": _round(stop * reward_risk, tick),
        "stop_pct": round(stop / price * 100, 3) if price else None,
        "basis": "SL 1.5 x ATR(14) of 15m candles, TP = SL x R:R",
    }
