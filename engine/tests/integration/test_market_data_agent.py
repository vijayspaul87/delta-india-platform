"""Market Data agent end to end: fake Delta WS server + mocked REST + real Postgres/Redis."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
import respx
from websockets.asyncio.server import serve

from engine.agents.market_data.agent import MarketDataAgent, MarketDataConfig
from engine.common.delta.client import DeltaClient
from engine.common.marketdata.store import MarketDataStore

REST = "https://rest.test"
BOOK = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "ob_updates_btcusd_testnet.json").read_text()
)


class FakePublic:
    def __init__(self):
        self.connections = 0
        self.received: list[dict] = []
        self.drop_first_after: float | None = None
        self.skip_seq_once = False

    async def handler(self, ws):
        self.connections += 1
        conn_no = self.connections
        try:
            async for raw in ws:
                msg = json.loads(raw)
                self.received.append(msg)
                if msg["type"] == "subscribe":
                    names = [c["name"] for c in msg["payload"]["channels"]]
                    await ws.send(
                        json.dumps(
                            {"type": "subscriptions", "channels": msg["payload"]["channels"]}
                        )
                    )
                    if "ob_updates" in names:
                        await self._send_book(ws)
                    if "trades" in names:
                        await self._send_market(ws)
                    if conn_no == 1 and self.drop_first_after is not None:
                        await asyncio.sleep(self.drop_first_after)
                        await ws.close()
                        return
        except Exception:
            pass

    async def _send_book(self, ws):
        msgs = BOOK[:10]
        if self.skip_seq_once:
            self.skip_seq_once = False
            msgs = msgs[:5] + msgs[6:]  # drop one update -> seq gap
        now_us = int(time.time() * 1_000_000)
        for m in msgs:
            # current timestamps, so Timescale retention can't drop the rows mid-test
            await ws.send(json.dumps({**m, "ts": now_us}))

    async def _send_market(self, ws):
        now = int(time.time())
        cst = (now // 60) * 60
        us = now * 1_000_000
        for m in [
            {
                "type": "trades",
                "sy": "BTCUSD",
                "p": "48161.0",
                "r": "t",
                "s": 30.0,
                "t": us + 1,
                "ts": us + 2,
            },
            {"type": "mark_price", "sy": "MARK:BTCUSD", "p": "48152.5", "ts": us + 3},
            {
                "type": "candlestick_1m",
                "sy": "BTCUSD",
                "res": "1m",
                "cst": (cst - 60) * 10**6,
                "o": 1.0,
                "h": 2.0,
                "l": 0.5,
                "c": 1.5,
                "v": 10.0,
                "ts": us,
            },
            {
                "type": "candlestick_1m",
                "sy": "BTCUSD",
                "res": "1m",
                "cst": cst * 10**6,
                "o": 1.5,
                "h": 2.0,
                "l": 1.0,
                "c": 1.8,
                "v": 3.0,
                "ts": us + 4,
            },
            {
                "type": "funding_rate",
                "sy": "BTCUSD",
                "fr": 0.01,
                "fi": 28800,
                "nfr": us + 10**9,
                "ts": us + 5,
            },
            {"type": "system_status", "event": "snapshot", "status": "live", "timestamp": us},
            {
                "type": "ticker",
                "sy": "BTCUSD",
                "ts": us,
                "sp": "48188",
                "d": [{"s": "BTCUSD", "i": 84, "m": "48152.5", "q": ["1", "1", "1", "1", None]}],
            },
            {"type": "heartbeat"},
        ]:
            await ws.send(json.dumps(m))


def rest_candles(request):
    p = request.url.params
    start, end = int(p["start"]), int(p["end"])
    now = int(time.time())
    rows = [
        {"time": t, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.6, "volume": 11.0}
        for t in range(start - start % 60, min(end, now) + 1, 60)
    ]
    return httpx.Response(200, json={"success": True, "result": rows[::-1]})


@pytest.fixture
def rest_mock():
    with respx.mock(assert_all_called=False) as m:
        m.get(url__startswith=f"{REST}/v2/products").mock(
            return_value=httpx.Response(
                200,
                json={
                    "success": True,
                    "result": [{"id": 84, "symbol": "BTCUSD", "tick_size": "0.5", "state": "live"}],
                    "meta": {"after": None},
                },
            )
        )
        m.get(url__startswith=f"{REST}/v2/history/candles").mock(side_effect=rest_candles)
        yield m


async def wait_for(cond, timeout=8.0):
    async with asyncio.timeout(timeout):
        while not await cond():
            await asyncio.sleep(0.05)


async def start_agent(pg_pool, bus, url):
    cfg = MarketDataConfig(
        public_ws_url=url,
        private_ws_url=url,
        symbols=["BTCUSD"],
        resolutions=["1m"],
        mark_candles=False,
        book_snapshot_interval_s=0.2,
        candle_verify_interval_s=0.5,
        health_interval_s=0.2,
        backfill_on_start_hours=1,
        ws_kwargs={"heartbeat_timeout_s": 5.0, "backoff_base_s": 0.05, "backoff_max_s": 0.1},
    )
    store = MarketDataStore(pg_pool, flush_interval_s=0.1)
    rest = DeltaClient(REST)
    agent = MarketDataAgent(cfg, rest=rest, store=store, bus=bus)
    task = asyncio.create_task(agent.run())
    return agent, task, rest


async def fetchval(pool, q, *args):
    async with pool.acquire() as c:
        return await c.fetchval(q, *args)


async def test_agent_stores_publishes_and_recovers_from_drop(pg_pool, bus, rest_mock):
    fake = FakePublic()
    fake.drop_first_after = 0.6
    async with serve(fake.handler, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        agent, task, rest = await start_agent(pg_pool, bus, url)
        try:
            # startup backfill stores ~60 REST candles (1 hour of 1m) before the feed starts
            async def backfilled():
                n = await fetchval(pg_pool, "SELECT count(*) FROM candles WHERE source='rest'")
                return n >= 55

            await wait_for(backfilled)

            async def recovered():
                return (
                    fake.connections >= 2
                    and agent.public_ws.connected
                    and agent.books["BTCUSD"].ready
                )

            await wait_for(recovered)

            async def gap_closed():
                return (
                    await fetchval(
                        pg_pool,
                        "SELECT count(*) FROM data_gaps WHERE feed='ws_public' "
                        "AND gap_end IS NOT NULL AND backfilled",
                    )
                    == 1
                )

            await wait_for(gap_closed)

            async def stored():
                return (
                    await fetchval(pg_pool, "SELECT count(*) FROM ticks") >= 1
                    and await fetchval(pg_pool, "SELECT count(*) FROM mark_prices") >= 1
                    and await fetchval(pg_pool, "SELECT count(*) FROM orderbook_snapshots") >= 1
                    and await fetchval(pg_pool, "SELECT count(*) FROM funding_rates") >= 1
                )

            await wait_for(stored)

            # each connection subscribed again (resubscribe after reconnect)
            assert sum(1 for m in fake.received if m["type"] == "subscribe") >= 2
            assert len(await bus.read("md.trades")) >= 2  # one per connection
            assert await bus.read("md.book_snapshot")
            assert await fetchval(pg_pool, "SELECT count(*) FROM products") == 1

            async def healthy():
                h = await bus.health("market_data")
                return h is not None and h["public_connected"] and h["public_connects"] >= 2

            await wait_for(healthy)
            h = await bus.health("market_data")
            assert h["books_ready"] == {"BTCUSD": True} and h["stale_symbols"] == []
        finally:
            agent.stop()
            await asyncio.wait_for(task, 5)
            await rest.aclose()


async def test_book_seq_gap_triggers_resubscribe_and_recovers(pg_pool, bus, rest_mock):
    fake = FakePublic()
    fake.skip_seq_once = True
    async with serve(fake.handler, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        agent, task, rest = await start_agent(pg_pool, bus, url)
        try:

            async def resynced():
                return (
                    agent.stats["book_resyncs"] == 1
                    and agent.books["BTCUSD"].ready
                    and await fetchval(
                        pg_pool,
                        "SELECT count(*) FROM data_gaps WHERE "
                        "feed='book:BTCUSD' AND gap_end IS NOT NULL",
                    )
                    == 1
                )

            await wait_for(resynced)
            types = [m["type"] for m in fake.received]
            assert "unsubscribe" in types
            unsub = next(m for m in fake.received if m["type"] == "unsubscribe")
            assert unsub["payload"]["channels"] == [{"name": "ob_updates", "symbols": ["BTCUSD"]}]
            assert await fetchval(pg_pool, "SELECT reason FROM data_gaps") == "seq_gap"
        finally:
            agent.stop()
            await asyncio.wait_for(task, 5)
            await rest.aclose()
