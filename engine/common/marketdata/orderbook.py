"""Local L2 order book maintained from the `ob_updates` channel.

Rules from docs.delta.exchange (ob_updates), verified against live testnet messages:
- First message per subscription is action="snapshot" (full book), then action="update".
- seq must increase by exactly 1; on a gap, resubscribe and start over.
- Update levels: size "0" deletes the price, otherwise sets it.
- cs = CRC32 of "p0:s0,...,p9:s9|p0:s0,...,p9:s9" over the top 10 asks (ascending) and
  bids (descending), using the price/size strings exactly as received.
- action="error": resubscribe after a few seconds.
"""

from __future__ import annotations

import heapq
import zlib
from decimal import Decimal
from enum import StrEnum
from typing import Any


class BookResult(StrEnum):
    OK = "ok"
    RESYNC_SEQ_GAP = "seq_gap"
    RESYNC_CHECKSUM = "checksum_mismatch"
    RESYNC_ERROR = "exchange_error"
    RESYNC_NOT_READY = "update_before_snapshot"

    @property
    def needs_resync(self) -> bool:
        return self is not BookResult.OK


class OrderBook:
    def __init__(self, symbol: str, *, verify_checksum: bool = True) -> None:
        self.symbol = symbol
        self.verify_checksum = verify_checksum
        self._asks: dict[str, tuple[Decimal, str]] = {}  # price str -> (price, size str)
        self._bids: dict[str, tuple[Decimal, str]] = {}
        self.seq: int | None = None
        self.ts_us: int | None = None
        self.ready = False

    def reset(self) -> None:
        self._asks.clear()
        self._bids.clear()
        self.seq = None
        self.ready = False

    @staticmethod
    def _apply_levels(side: dict[str, tuple[Decimal, str]], levels: list[list[str]]) -> None:
        for price, size in levels:
            if Decimal(size) == 0:
                side.pop(price, None)
            else:
                side[price] = (Decimal(price), size)

    def apply(self, msg: dict[str, Any]) -> BookResult:
        action = msg.get("action")
        if action == "error":
            self.reset()
            return BookResult.RESYNC_ERROR
        seq = int(msg["seq"])
        if action == "snapshot":
            self.reset()
        elif not self.ready:
            return BookResult.RESYNC_NOT_READY
        elif self.seq is None or seq != self.seq + 1:
            self.reset()
            return BookResult.RESYNC_SEQ_GAP
        self._apply_levels(self._asks, msg.get("a") or [])
        self._apply_levels(self._bids, msg.get("b") or [])
        self.seq = seq
        self.ts_us = msg.get("ts")
        self.ready = True
        if self.verify_checksum and "cs" in msg and self.checksum() != int(msg["cs"]):
            self.reset()
            return BookResult.RESYNC_CHECKSUM
        return BookResult.OK

    def asks(self, n: int) -> list[tuple[str, str]]:
        top = heapq.nsmallest(n, self._asks.items(), key=lambda kv: kv[1][0])
        return [(p, v[1]) for p, v in top]

    def bids(self, n: int) -> list[tuple[str, str]]:
        top = heapq.nlargest(n, self._bids.items(), key=lambda kv: kv[1][0])
        return [(p, v[1]) for p, v in top]

    def levels(self) -> tuple[list[tuple[Decimal, Decimal]], list[tuple[Decimal, Decimal]]]:
        """The whole book (bids, asks) as (price, size), for the wall finder."""
        return (
            [(p, Decimal(s)) for p, s in self._bids.values()],
            [(p, Decimal(s)) for p, s in self._asks.values()],
        )

    def checksum(self) -> int:
        a = ",".join(f"{p}:{s}" for p, s in self.asks(10))
        b = ",".join(f"{p}:{s}" for p, s in self.bids(10))
        return zlib.crc32(f"{a}|{b}".encode())

    def best_bid(self) -> Decimal | None:
        top = self.bids(1)
        return Decimal(top[0][0]) if top else None

    def best_ask(self) -> Decimal | None:
        top = self.asks(1)
        return Decimal(top[0][0]) if top else None

    @property
    def depth(self) -> tuple[int, int]:
        return len(self._bids), len(self._asks)
