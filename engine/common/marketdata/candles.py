"""Track live candles from the candlestick channel and detect when one closes.

Each WS candle message carries `cst` (candle start). When a message for a later start time
arrives, the previous candle is final and is returned with closed=True.
"""

from __future__ import annotations

import dataclasses

from engine.common.marketdata.events import Candle

Key = tuple[str, str, bool]


class CandleTracker:
    def __init__(self) -> None:
        self._current: dict[Key, Candle] = {}

    def update(self, c: Candle) -> Candle | None:
        key = (c.symbol, c.resolution, c.is_mark)
        cur = self._current.get(key)
        if cur is not None and c.start_s < cur.start_s:
            return None  # late message for an already-closed candle
        self._current[key] = c
        if cur is not None and c.start_s > cur.start_s:
            return dataclasses.replace(cur, closed=True)
        return None

    def current(self, symbol: str, resolution: str, is_mark: bool = False) -> Candle | None:
        return self._current.get((symbol, resolution, is_mark))

    def reset(self) -> None:
        """Forget in-progress candles (after a disconnect we can't know they are complete)."""
        self._current.clear()
