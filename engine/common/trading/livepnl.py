"""Open P&L after fees, per position: what the lock screen shows
(engine/agents/alerts/pnlticker.py, api/routes/phones.py).

Mark-to-market profit minus the fees of getting in and out as market orders (taker rate plus 18 %
GST, as Delta India charges). An estimate: a limit fill is cheaper, funding is not in it.
Read-only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from engine.common import jsonx

GST = Decimal("0.18")
TAKER = Decimal("0.0005")  # when the product does not say
NAMES = {"BTCUSD": "BTC", "XAUTUSD": "Gold"}


@dataclass
class Live:
    symbol: str
    long: bool
    net: float  # dollars, after fees

    @property
    def name(self) -> str:
        return NAMES.get(self.symbol, self.symbol)


def net_pnl(
    size: int, entry: Decimal, mark: Decimal, cv: Decimal, taker: Decimal, inverse: bool = False
) -> Decimal:
    """Signed size (minus = short); the P&L if closed at `mark` by a market order."""
    rate = taker * (1 + GST)
    if inverse:
        gross = size * cv * (1 / entry - 1 / mark)
        return gross - abs(size) * cv * (1 / entry + 1 / mark) * rate
    return size * cv * (mark - entry) - abs(size) * cv * (entry + mark) * rate


async def open_rows(pool: Any) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT o.symbol, o.size, o.entry_price, o.unrealized_pnl, p.contract_value, p.raw,"
        " coalesce(m.price, o.mark_price) AS mark"
        " FROM positions o LEFT JOIN products p ON p.symbol = o.symbol"
        " LEFT JOIN LATERAL (SELECT price FROM mark_prices WHERE symbol = o.symbol"
        "  ORDER BY ts DESC LIMIT 1) m ON true"
        " WHERE o.size <> 0 ORDER BY o.symbol"
    )
    return [dict(r) for r in rows]


def live(rows: list[dict[str, Any]], marks: Mapping[str, Decimal] | None = None) -> list[Live]:
    """`marks`: newer prices than the database's, by symbol. A position whose price or
    contract is unknown falls back to Delta's own figure (before fees)."""
    out = []
    for r in rows:
        mark = (marks or {}).get(r["symbol"]) or r["mark"]
        raw = r["raw"] or {}
        if isinstance(raw, str | bytes):
            raw = jsonx.loads(raw)
        if r["entry_price"] and mark and r["contract_value"]:
            net = net_pnl(
                int(r["size"]), Decimal(r["entry_price"]), Decimal(mark),
                Decimal(r["contract_value"]),
                Decimal(str(raw.get("taker_commission_rate") or TAKER)),
                raw.get("notional_type") == "inverse",
            )  # fmt: skip
        else:
            net = Decimal(r["unrealized_pnl"] or 0)
        out.append(Live(r["symbol"], r["size"] > 0, float(net)))
    return out
