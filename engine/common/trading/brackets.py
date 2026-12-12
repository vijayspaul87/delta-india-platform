"""Stop-loss and take-profit prices from the owner's defaults (Risk page): the stop at
`stop_pct` % from the entry, or a given stop; the take-profit `reward_risk` times the stop
distance on the other side (1:2 -> reward_risk 2)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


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
) -> tuple[Decimal, Decimal]:
    """(stop-loss, take-profit) for a buy (long) or sell (short) entering at `entry`."""
    long = side == "buy"
    dist = abs(entry - stop) if stop is not None else entry * stop_pct / 100
    sl = stop if stop is not None else (entry - dist if long else entry + dist)
    tp = entry + dist * reward_risk if long else entry - dist * reward_risk
    return _round(sl, tick), _round(tp, tick)
