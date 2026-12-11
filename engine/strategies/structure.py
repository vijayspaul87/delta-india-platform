"""Market structure: confirmed swing points, break of structure (BOS) and change of character
(CHoCH), computed without look-ahead (a swing is only known `k` bars after it formed).

Vocabulary (smart-money style):
- swing high/low: a bar whose high/low is the extreme of the `k` bars on each side;
- BOS up: a close above the last unbroken swing high while structure is already up
  (trend continuation); CHoCH up: the same break while structure was down (reversal).
  Mirrored for down.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.strategies.ta import NA, Bar, isna


@dataclass
class StructureState:
    """Per-bar structure, as known at that bar's close."""

    swing_high: float  # last confirmed swing high price (nan if none)
    swing_low: float
    swing_high_bar: int
    swing_low_bar: int
    trend: int  # +1 up (last break was up), -1 down, 0 unknown
    bos_up: bool  # this bar broke the swing high with structure already up
    bos_down: bool
    choch_up: bool  # this bar broke the swing high while structure was down
    choch_down: bool
    broken_level: float  # the level broken on this bar (nan if none)


def market_structure(bars: Sequence[Bar], k: int = 3) -> list[StructureState]:
    n = len(bars)
    out: list[StructureState] = []
    sh = sl = NA
    shb = slb = -1
    sh_broken = sl_broken = True
    trend = 0
    for i in range(n):
        # a swing at bar j = i - k is confirmed now (k bars on both sides)
        j = i - k
        if j - k >= 0:
            hj = bars[j].high
            lj = bars[j].low
            left = bars[j - k : j]
            right = bars[j + 1 : i + 1]
            if all(hj > b.high for b in left) and all(hj >= b.high for b in right):
                sh, shb, sh_broken = hj, j, False
            if all(lj < b.low for b in left) and all(lj <= b.low for b in right):
                sl, slb, sl_broken = lj, j, False
        c = bars[i].close
        bos_up = bos_down = choch_up = choch_down = False
        level = NA
        if not sh_broken and not isna(sh) and c > sh:
            sh_broken = True
            level = sh
            if trend == 1:
                bos_up = True
            else:
                choch_up = True
            trend = 1
        elif not sl_broken and not isna(sl) and c < sl:
            sl_broken = True
            level = sl
            if trend == -1:
                bos_down = True
            else:
                choch_down = True
            trend = -1
        out.append(
            StructureState(sh, sl, shb, slb, trend, bos_up, bos_down, choch_up, choch_down, level)
        )
    return out
