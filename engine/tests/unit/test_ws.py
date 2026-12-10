"""DeltaWebSocket against a local fake Delta server."""

import asyncio
import json

import pytest
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from engine.common.delta.signing import sign
from engine.common.delta.ws import DeltaWebSocket, ws_auth_message
from engine.common.secrets import DeltaCredentials, KeyKind

CREDS = DeltaCredentials(KeyKind.READ, "k-123", "s-456")


class FakeDelta:
    """Records what clients send; behaviour per connection is scripted."""

    def __init__(self):
        self.connections = 0
        self.received: list[list[dict]] = []
        self.auth_ok = True
        self.silent_after_subscribe = False  # stop sending heartbeats
        self.drop_after: float | None = None  # close connection after N seconds
        self.reject_429 = 0  # number of handshakes to reject with HTTP 429

    def process_request(self, connection, request):
        if self.reject_429 > 0:
            self.reject_429 -= 1
            return Response(429, "Too Many Requests", Headers(), b"")
        return None

    async def handler(self, ws):
        self.connections += 1
        got: list[dict] = []
        self.received.append(got)
        drop_task = None
        if self.drop_after is not None:
            drop_task = asyncio.create_task(self._drop(ws, self.drop_after))
        try:
            async for raw in ws:
                msg = json.loads(raw)
                got.append(msg)
                if msg["type"] == "key-auth":
                    await ws.send(
                        json.dumps(
                            {
                                "type": "key-auth",
                                "success": self.auth_ok,
                                "status": "authenticated" if self.auth_ok else "invalid_signature",
                            }
                        )
                    )
                elif msg["type"] == "subscribe":
                    await ws.send(
                        json.dumps(
                            {"type": "subscriptions", "channels": msg["payload"]["channels"]}
                        )
                    )
                    await ws.send(json.dumps({"type": "trades", "sy": "BTCUSD", "p": "1"}))
                    if not self.silent_after_subscribe:
                        await ws.send(json.dumps({"type": "heartbeat"}))
        except Exception:
            pass
        finally:
            if drop_task:
                drop_task.cancel()

    async def _drop(self, ws, after):
        await asyncio.sleep(after)
        await ws.close()


@pytest.fixture
async def fake():
    f = FakeDelta()
    async with serve(f.handler, "127.0.0.1", 0, process_request=f.process_request) as server:
        port = server.sockets[0].getsockname()[1]
        f.url = f"ws://127.0.0.1:{port}"
        yield f


def make(fake, **kw):
    events = {"messages": [], "connected": 0, "disconnected": []}

    async def on_message(m):
        events["messages"].append(m)

    async def on_connected():
        events["connected"] += 1

    async def on_disconnected(reason):
        events["disconnected"].append(reason)

    defaults = dict(
        heartbeat_timeout_s=1.0, backoff_base_s=0.01, backoff_max_s=0.05, auth_timeout_s=1.0
    )
    defaults.update(kw)
    ws = DeltaWebSocket(
        fake.url,
        name="test",
        channels=[{"name": "trades", "symbols": ["BTCUSD"]}],
        on_message=on_message,
        on_connected=on_connected,
        on_disconnected=on_disconnected,
        **defaults,
    )
    return ws, events


async def run_until(ws, cond, timeout=5.0):
    task = asyncio.create_task(ws.run())
    try:
        async with asyncio.timeout(timeout):
            while not cond():
                await asyncio.sleep(0.01)
    finally:
        await ws.stop()
        await asyncio.wait_for(task, 2)


async def test_subscribes_and_dispatches(fake):
    ws, ev = make(fake)
    await run_until(ws, lambda: ev["messages"])
    first = fake.received[0]
    assert first[0] == {"type": "enable_heartbeat"}
    assert first[1]["type"] == "subscribe"
    assert first[1]["payload"]["channels"] == [{"name": "trades", "symbols": ["BTCUSD"]}]
    # control messages (subscriptions, heartbeat) are not passed to the handler
    assert ev["messages"] == [{"type": "trades", "sy": "BTCUSD", "p": "1"}]
    assert ev["connected"] == 1


async def test_auth_before_subscribe(fake):
    ws, ev = make(fake, credentials=CREDS)
    await run_until(ws, lambda: ev["messages"])
    types = [m["type"] for m in fake.received[0]]
    assert types == ["enable_heartbeat", "key-auth", "subscribe"]
    auth = fake.received[0][1]["payload"]
    assert auth["api-key"] == "k-123"
    assert auth["signature"] == sign("s-456", "GET", auth["timestamp"], "/live", "", "")


def test_auth_message_shape():
    m = ws_auth_message(CREDS, 1700000000.9)
    assert m["payload"]["timestamp"] == "1700000000"
    assert set(m["payload"]) == {"api-key", "signature", "timestamp"}


async def test_auth_failure_does_not_subscribe(fake):
    fake.auth_ok = False
    ws, ev = make(fake, credentials=CREDS)
    await run_until(ws, lambda: ev["disconnected"])
    assert "auth failed" in ev["disconnected"][0]
    assert all(m["type"] != "subscribe" for m in fake.received[0])
    assert ev["connected"] == 0


async def test_reconnects_after_drop_and_resubscribes(fake):
    fake.drop_after = 0.2
    ws, ev = make(fake)
    await run_until(ws, lambda: ev["connected"] >= 3)
    assert fake.connections >= 3
    for conn in fake.received[:3]:
        assert any(m["type"] == "subscribe" for m in conn)
    assert len(ev["disconnected"]) >= 2


async def test_heartbeat_timeout_triggers_reconnect(fake):
    fake.silent_after_subscribe = True
    ws, ev = make(fake, heartbeat_timeout_s=0.3)
    await run_until(ws, lambda: ev["connected"] >= 2)
    assert "heartbeat timeout" in ev["disconnected"]


async def test_429_waits_long(fake):
    fake.reject_429 = 1
    ws, ev = make(fake, rate_limited_wait_s=0.3)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await run_until(ws, lambda: ev["connected"] >= 1)
    assert "handshake HTTP 429" in ev["disconnected"]
    assert loop.time() - t0 >= 0.3


async def test_connect_budget_limits_reconnect_rate(fake):
    fake.drop_after = 0.05
    ws, ev = make(fake, max_connects_per_window=2, connect_window_s=0.6)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await run_until(ws, lambda: ev["connected"] >= 3)
    assert loop.time() - t0 >= 0.55  # third connect had to wait for the window


async def test_resubscribe_sends_unsub_then_sub(fake):
    ws, ev = make(fake)
    task = asyncio.create_task(ws.run())
    async with asyncio.timeout(3):
        while not ev["messages"]:
            await asyncio.sleep(0.01)
    await ws.resubscribe("ob_updates", ["BTCUSD"])
    async with asyncio.timeout(3):
        while len(fake.received[0]) < 4:
            await asyncio.sleep(0.01)
    await ws.stop()
    await task
    assert [m["type"] for m in fake.received[0][2:4]] == ["unsubscribe", "subscribe"]


async def test_subscription_errors_recorded(fake):
    async def handler(ws_):
        async for raw in ws_:
            if json.loads(raw)["type"] == "subscribe":
                await ws_.send(
                    json.dumps(
                        {
                            "type": "subscriptions",
                            "channels": [
                                {"name": "orders", "error": "subscription forbidden on orders"}
                            ],
                        }
                    )
                )
                await ws_.send(json.dumps({"type": "x"}))

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        fake.url = f"ws://127.0.0.1:{port}"
        ws, ev = make(fake)
        await run_until(ws, lambda: ev["messages"])
    assert ws.subscription_errors == {"orders": "subscription forbidden on orders"}


async def test_handler_exception_does_not_kill_connection(fake):
    calls = []

    async def bad(m):
        calls.append(m)
        raise ValueError("boom")

    ws, ev = make(fake)
    ws._on_message = bad
    await run_until(ws, lambda: calls)
    assert ev["disconnected"] == []


async def test_failing_hooks_do_not_kill_the_feed(fake):
    """A failing on_connected forces a retry; a failing on_disconnected is only logged."""
    fake.drop_after = 0.15
    calls = {"connected": 0, "disconnected": 0}

    async def on_connected():
        calls["connected"] += 1
        if calls["connected"] == 1:
            raise RuntimeError("REST resync failed")

    async def on_disconnected(reason):
        calls["disconnected"] += 1
        raise RuntimeError("db down")

    ws, _ = make(fake)
    ws._on_connected = on_connected
    ws._on_disconnected = on_disconnected
    await run_until(ws, lambda: calls["connected"] >= 3)
    assert calls["disconnected"] >= 2
