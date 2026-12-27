"""What a lot is worth, from Delta's own product data, and checked on an open position.

A linear (vanilla) contract earns contract_value x the price move, per lot: 1 lot of XAUTUSD is
0.001 XAUT, so a move of $1.00 is $0.001 and $1 needs 1,000 lots; a move of one price step
($0.01) needs 100,000. A figure without its move is what reads wrong, so both are always given.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from typing import Any

from engine.common import jsonx


def lots_for(usd: Decimal, move: Decimal, per_lot: Decimal) -> int:
    """The fewest whole lots that make at least `usd` when the price moves `move`."""
    return int((usd / (move * per_lot)).to_integral_value(ROUND_CEILING))


def measured(size: Any, entry: Any, mark: Any, upnl: Any) -> Decimal | None:
    """$ per lot for a $1.00 move, as Delta itself pays it on an open position; None when the
    price is too close to the entry to measure it."""
    if None in (size, entry, mark, upnl):
        return None
    moved = (Decimal(mark) - Decimal(entry)) * Decimal(size)
    if not moved or abs(Decimal(mark) - Decimal(entry)) < Decimal(entry) / 2000:
        return None
    return Decimal(upnl) / moved


async def facts(pool: Any, symbol: str) -> dict[str, Any] | None:
    r = await pool.fetchrow(
        "SELECT p.contract_value, p.tick_size, p.raw, o.size, o.entry_price, o.mark_price,"
        " o.unrealized_pnl FROM products p LEFT JOIN positions o ON o.symbol = p.symbol"
        " AND o.size <> 0 WHERE p.symbol = $1",
        symbol,
    )
    if r is None or not r["contract_value"]:
        return None
    raw = r["raw"]
    raw = (jsonx.loads(raw) if isinstance(raw, str | bytes) else raw) or {}
    cv = Decimal(r["contract_value"])
    inverse = raw.get("notional_type") == "inverse"
    per_lot = None if inverse else cv
    tick = Decimal(r["tick_size"]) if r["tick_size"] else None
    limit = raw.get("position_size_limit")
    got = None
    if per_lot:
        got = measured(r["size"], r["entry_price"], r["mark_price"], r["unrealized_pnl"])
    return {
        "symbol": symbol,
        "contract_value": cv,
        "unit": raw.get("contract_unit_currency") or "",
        "tick_size": tick,
        "inverse": inverse,
        "usd_per_point_per_lot": per_lot,
        "lots_for_usd_per_point": lots_for(Decimal(1), Decimal(1), per_lot) if per_lot else None,
        "lots_for_usd_per_tick": lots_for(Decimal(1), tick, per_lot) if per_lot and tick else None,
        "max_lots": int(limit) if limit else None,
        # Delta's own profit on the open position gives the same figure within 2 %
        "checked": abs(got / per_lot - 1) < Decimal("0.02") if got and per_lot else None,
        "maker": raw.get("maker_commission_rate"),
        "taker": raw.get("taker_commission_rate"),
    }


def text(f: dict[str, Any]) -> str:
    """For Jarvis."""
    if f["inverse"]:
        return f"{f['symbol']}: an inverse contract, not priced in $ per lot here."
    out = (
        f"{f['symbol']}: 1 lot = {f['contract_value'].normalize():f} {f['unit']}. To make (or lose)"
        f" $1: {f['lots_for_usd_per_point']:,} lots when the price moves $1.00"
    )
    if f["lots_for_usd_per_tick"]:
        out += (
            f", {f['lots_for_usd_per_tick']:,} lots when it moves ${f['tick_size'].normalize():f}"
        )
        if f["max_lots"] and f["lots_for_usd_per_tick"] > f["max_lots"]:
            out += f" (more than Delta's {f['max_lots']:,} lot limit)"
    if f["checked"] is not None:
        out += (
            ". Delta's profit on the open position agrees"
            if f["checked"]
            else ". WARNING: Delta's profit on the open position does not agree"
        )
    return out + "."
