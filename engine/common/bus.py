"""Redis Streams event bus and agent health heartbeats.

Each event becomes one stream entry: {"kind": <event kind>, "data": <json>}. Streams are
capped (approximate MAXLEN) so Redis memory stays bounded; durable history lives in Postgres.
"""

from __future__ import annotations

from typing import Any, cast

from redis.asyncio import Redis

from engine.common import jsonx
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
                    (entry_id.decode(), fields[b"kind"].decode(), jsonx.loads(fields[b"data"]))
                )
        return out

    async def publish_json(self, stream: str, kind: str, data: dict[str, Any]) -> bytes:
        return await self.publish_raw(stream, kind, jsonx.dumps(data, default=str))

    # ------------------------------------------------------- consumer groups
    # At-least-once delivery: entries stay pending until acked, and entries left pending by a
    # crashed consumer are reclaimed after `min_idle_ms`. Handlers must be idempotent.

    async def ensure_group(self, stream: str, group: str) -> None:
        try:
            await self.redis.xgroup_create(self._s(stream), group, id="0", mkstream=True)
        except Exception as e:  # BUSYGROUP: already exists
            if "BUSYGROUP" not in str(e):
                raise

    async def read_group(
        self,
        group: str,
        consumer: str,
        streams: list[str],
        *,
        count: int = 50,
        block_ms: int | None = 1000,
        min_idle_ms: int = 30_000,
    ) -> list[tuple[str, str, str, dict[str, Any]]]:
        """Returns (stream, entry_id, kind, data). Reclaimed stale entries come first."""
        out: list[tuple[str, str, str, dict[str, Any]]] = []
        for stream in streams:
            res = await self.redis.xautoclaim(
                self._s(stream), group, consumer, min_idle_time=min_idle_ms, count=count
            )
            for entry_id, fields in res[1] if len(res) > 1 else []:
                if fields:
                    out.append((stream, *self._decode(entry_id, fields)))
        if out:
            return out
        res2 = cast(
            list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]],
            await self.redis.xreadgroup(
                group, consumer, {self._s(s): ">" for s in streams}, count=count, block=block_ms
            ),
        )
        for stream_name, entries in res2 or []:
            name = stream_name.decode()[len(self.prefix) :]
            for entry_id, fields in entries:
                out.append((name, *self._decode(entry_id, fields)))
        return out

    @staticmethod
    def _decode(entry_id: bytes, fields: dict[bytes, bytes]) -> tuple[str, str, dict[str, Any]]:
        return entry_id.decode(), fields[b"kind"].decode(), jsonx.loads(fields[b"data"])

    async def ack(self, stream: str, group: str, entry_id: str) -> None:
        await self.redis.xack(self._s(stream), group, entry_id)

    async def heartbeat(self, agent: str, status: dict[str, Any], ttl_s: int = 30) -> None:
        await self.redis.set(self._s(f"health:{agent}"), jsonx.dumps(status), ex=ttl_s)

    async def health(self, agent: str) -> dict[str, Any] | None:
        raw = await self.redis.get(self._s(f"health:{agent}"))
        return jsonx.loads(raw) if raw else None

    async def aclose(self) -> None:
        await self.redis.aclose()
