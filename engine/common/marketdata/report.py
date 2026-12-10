"""Data-quality checks behind scripts/md_gap_report.py (Phase 2 acceptance)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


def missing_starts(stored: set[int], start_s: int, end_s: int, res_s: int) -> list[int]:
    """Candle start times in [start_s, end_s) that are not stored."""
    first = -(-start_s // res_s) * res_s  # round up to the grid
    return [t for t in range(first, end_s, res_s) if t not in stored]


def _eq(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return Decimal(str(a)) == Decimal(str(b))


def compare_with_rest(db: dict[int, dict[str, Any]], rest: list[dict[str, Any]]) -> list[int]:
    """Start times where the stored candle differs from REST (or is missing)."""
    bad = []
    for r in rest:
        t = int(r["time"])
        d = db.get(t)
        if d is None or not all(
            _eq(d[k], r[k]) for k in ("open", "high", "low", "close", "volume")
        ):
            bad.append(t)
    return bad


def collapse(ts: list[int], res_s: int) -> list[tuple[int, int]]:
    """[60,120,180,600] -> [(60,180),(600,600)] for readable output."""
    out: list[tuple[int, int]] = []
    for t in ts:
        if out and t == out[-1][1] + res_s:
            out[-1] = (out[-1][0], t)
        else:
            out.append((t, t))
    return out


@dataclass
class SeriesReport:
    symbol: str
    resolution: str
    expected: int = 0
    missing: list[int] = field(default_factory=list)
    mismatched: list[int] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.mismatched
