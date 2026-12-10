"""Closed positions (round trips) derived from fills, and realized PnL.

A round trip starts when a symbol's position leaves zero and ends when it returns to zero
(a fill that flips the position closes one trip and opens the next). PnL is gross of fees
and funding (not tracked yet). Vanilla: qty * contract_value * (exit - entry) * direction;
inverse: qty * contract_value * (1/entry - 1/exit) * direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass
class ClosedPosition:
    symbol: str
    direction: int  # +1 long, -1 short
    size: Decimal  # max absolute size reached
    entry_price: Decimal
    exit_price: Decimal
    realized_pnl: Decimal
    opened_at: datetime
    closed_at: datetime
    fills: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": "long" if self.direction > 0 else "short",
            "size": self.size,
            "entry_price": self.entry_price,
            "exit_price": self.exit_price,
            "realized_pnl": self.realized_pnl,
            "opened_at": self.opened_at,
            "closed_at": self.closed_at,
            "duration_s": (self.closed_at - self.opened_at).total_seconds(),
            "fills": self.fills,
        }


def _pnl(
    qty: Decimal, entry: Decimal, exit_: Decimal, direction: int, cv: Decimal, inverse: bool
) -> Decimal:
    if inverse:
        return qty * cv * (1 / entry - 1 / exit_) * direction
    return qty * cv * (exit_ - entry) * direction


def closed_positions(
    fills: list[dict[str, Any]], contract_values: dict[str, tuple[Decimal, bool]]
) -> list[ClosedPosition]:
    """fills: dicts with symbol, side, size, price, ts, sorted by ts.
    contract_values: symbol -> (contract_value, is_inverse)."""
    out: list[ClosedPosition] = []
    state: dict[str, dict[str, Any]] = {}
    for f in fills:
        sym = f["symbol"]
        cv, inverse = contract_values.get(sym, (Decimal(1), False))
        sign = 1 if f["side"] == "buy" else -1
        qty_left = Decimal(str(f["size"]))
        price = Decimal(str(f["price"]))
        while qty_left > 0:
            st = state.get(sym)
            if st is None or st["pos"] == 0:
                st = {
                    "pos": Decimal(0),
                    "dir": sign,
                    "entry_cost": Decimal(0),
                    "entry_qty": Decimal(0),
                    "exit_cost": Decimal(0),
                    "exit_qty": Decimal(0),
                    "max": Decimal(0),
                    "opened": f["ts"],
                    "fills": 0,
                    "pnl": Decimal(0),
                }
                state[sym] = st
            st["fills"] += 1
            if sign == st["dir"]:  # adding
                st["pos"] += qty_left * sign
                st["entry_cost"] += qty_left * price
                st["entry_qty"] += qty_left
                st["max"] = max(st["max"], abs(st["pos"]))
                qty_left = Decimal(0)
                continue
            # reducing
            take = min(qty_left, abs(st["pos"]))
            avg_entry = st["entry_cost"] / st["entry_qty"]
            st["pnl"] += _pnl(take, avg_entry, price, st["dir"], cv, inverse)
            st["exit_cost"] += take * price
            st["exit_qty"] += take
            st["pos"] += take * sign
            qty_left -= take
            if st["pos"] == 0:
                out.append(
                    ClosedPosition(
                        sym,
                        st["dir"],
                        st["max"],
                        avg_entry,
                        st["exit_cost"] / st["exit_qty"],
                        st["pnl"],
                        st["opened"],
                        f["ts"],
                        st["fills"],
                    )
                )
                state.pop(sym)
    return out
