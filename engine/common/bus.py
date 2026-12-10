"""Redis Streams event bus and agent health heartbeats.

Each event becomes one stream entry: {"kind": <event kind>, "data": <json>}. Streams are
capped (approximate MAXLEN) so Redis memory stays bounded; durable history lives in Postgres.
"""

from __future__ import annotations

from typing import Any, cast

import orjson
from redis.asyncio import Redis

from engine.common.marketdata.events import Event

# kind -> stream name
STREAMS: dict[str, str] = {
    "trade": "md.trades",
    "book_top": "md.book_top",
    "ticker": "md.ticker",
    "mark_price": "md.mark_price",
    "candle": "md.candles",
    "funding_rate": "md.funding",
    "book_snapshot": "md.book_snapshot",
    "system_status": "md.system",
    "product_update": "md.system",
    "data_gap": "md.system",
    "order_update": "acct.orders",
    "position_update": "acct.positions",
    "margin_update": "acct.margins",
    "fill": "acct.fills",
    "account_snapshot": "acct.snapshots",
}


def stream_for(kind: str) -> str:
    return STREAMS.get(kind, "md.other")


class RedisBus:
    def __init__(self, redis: Redis, *, maxlen: int = 100_000, prefix: str = "") -> None:
        self.redis = redis
        self.maxlen = maxlen
        self.prefix = prefix

    @classmethod
    def from_url(cls, url: str, **kw: Any) -> RedisBus:
        return cls(Redis.from_url(url), **kw)

    def _s(self, name: str) -> str:
        return self.prefix + name

    async def publish(self, event: Event) -> bytes:
        return await self.publish_raw(stream_for(event.KIND), event.KIND, event.to_json())

    async def publish_many(self, events: list[Event]) -> None:
        if not events:
            return
        pipe = self.redis.pipeline(transaction=False)
        for e in events:
            pipe.xadd(
                self._s(stream_for(e.KIND)),
                {"kind": e.KIND, "data": e.to_json()},
                maxlen=self.maxlen,
                approximate=True,
            )
        await pipe.execute()

    async def publish_raw(self, stream: str, kind: str, data: bytes) -> bytes:
        entry_id = await self.redis.xadd(
            self._s(stream), {"kind": kind, "data": data}, maxlen=self.maxlen, approximate=True
        )
        return cast(bytes, entry_id)

    async def read(
        self, stream: str, last_id: str = "0", count: int = 100, block_ms: int | None = None
    ) -> list[tuple[str, str, dict[str, Any]]]:
        """Read entries after last_id. Returns (entry_id, kind, data) tuples."""
        res = cast(
            list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]],
            await self.redis.xread({self._s(stream): last_id}, count=count, block=block_ms),
        )
        out: list[tuple[str, str, dict[str, Any]]] = []
        for _stream, entries in res or []:
            for entry_id, fields in entries:
                out.append(
                    (entry_id.decode(), fields[b"kind"].decode(), orjson.loads(fields[b"data"]))
                )
        return out

    async def heartbeat(self, agent: str, status: dict[str, Any], ttl_s: int = 30) -> None:
        await self.redis.set(self._s(f"health:{agent}"), orjson.dumps(status), ex=ttl_s)

    async def health(self, agent: str) -> dict[str, Any] | None:
        raw = await self.redis.get(self._s(f"health:{agent}"))
        return orjson.loads(raw) if raw else None

    async def aclose(self) -> None:
        await self.redis.aclose()
