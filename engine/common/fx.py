"""Rupee display: amounts stay in USD everywhere; the owner's USD -> INR rate (Settings ->
Account, table display_settings) only adds "≈ ₹..." next to them. No rate set: no rupees."""

from __future__ import annotations

from decimal import Decimal
from typing import Any


async def usd_inr(pool: Any) -> Decimal | None:
    v = await pool.fetchval("SELECT usd_inr FROM display_settings WHERE id = 1")
    return Decimal(v) if v else None


def indian_digits(n: int) -> str:
    """1234567 -> '12,34,567' (Indian grouping: thousands, then lakhs and crores)."""
    s = str(abs(n))
    head, groups = s[:-3], [s[-3:]]
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if n < 0 else "") + ",".join(groups)


def inr(usd: Any, rate: Decimal | None, *, signed: bool = False) -> str:
    """'≈ ₹5,850' (or '≈ +₹5,850' when signed); '' without a rate or an amount."""
    if rate is None or usd is None or usd == "":
        return ""
    v = round(Decimal(str(usd)) * rate)
    sign = ("+" if v > 0 else "-" if v < 0 else "") if signed else ("-" if v < 0 else "")
    return f"≈ {sign}₹{indian_digits(abs(int(v)))}"
