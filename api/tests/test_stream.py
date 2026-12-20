"""WS /stream through a real uvicorn server (ASGITransport can't do websockets)."""

import asyncio
import contextlib
import socket

import pytest
import uvicorn
import websockets

from api.tests.conftest import ORIGIN
from engine.common import jsonx


@pytest.fixture
async def server(api):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(api.app, lifespan="off", log_level="warning"))
    task = asyncio.create_task(srv.serve(sockets=[sock]))
    while not srv.started:
        await asyncio.sleep(0.01)
    yield f"ws://127.0.0.1:{port}/stream"
    srv.should_exit = True
    with contextlib.suppress(Exception):
        await asyncio.wait_for(task, 5)


async def recv(ws):
    return jsonx.loads(await asyncio.wait_for(ws.recv(), 5))


async def test_stream_requires_session_and_origin(api, server):
    with pytest.raises(websockets.ConnectionClosed) as e:
        async with websockets.connect(server, origin=ORIGIN) as ws:
            await ws.recv()
    assert e.value.rcvd.code == 4401
    await api.create_user()
    await api.login()
    cookie = f"sid={api.c.cookies.get('sid')}"
    with pytest.raises(websockets.InvalidStatus) as e2:
        async with websockets.connect(
            server, origin="https://evil.example", additional_headers={"cookie": cookie}
        ):
            pass
    assert e2.value.response.status_code == 403


async def test_stream_snapshot_events_and_ping(api, server, bus):
    await api.create_user()
    await api.login()
    cookie = f"sid={api.c.cookies.get('sid')}"
    async with websockets.connect(
        server, origin=ORIGIN, additional_headers={"cookie": cookie}
    ) as ws:
        snap = await recv(ws)
        assert snap["type"] == "snapshot" and snap["kill_switch"]["active"] is False
        assert (await recv(ws))["type"] == "health"
        await asyncio.sleep(0.1)
        await bus.publish_json("alerts", "kill.manual", {"severity": "critical"})
        ev = await recv(ws)
        assert ev == {
            "type": "event",
            "stream": "alerts",
            "kind": "kill.manual",
            "data": {"severity": "critical"},
        }
        await ws.send("ping")
        assert (await recv(ws))["type"] == "pong"


async def test_stream_marks_coalesced_and_candles_by_subscription(api, server, bus):
    await api.create_user()
    await api.login()
    cookie = f"sid={api.c.cookies.get('sid')}"
    async with websockets.connect(
        server, origin=ORIGIN, additional_headers={"cookie": cookie}
    ) as ws:
        await recv(ws)  # snapshot
        await recv(ws)  # health
        sub = {"type": "candles", "symbol": "BTCUSD", "resolution": "1m"}
        await ws.send(jsonx.dumps(sub))  # a binary frame works as well as text
        await asyncio.sleep(0.2)
        for px in ("50000", "50001", "50002"):
            await bus.publish_json("md.mark_price", "mark_price", {"symbol": "BTCUSD", "price": px})
        candle = {"symbol": "BTCUSD", "resolution": "1m", "start_s": 60, "close": "1"}
        await bus.publish_json("md.candles", "candle", candle)
        await bus.publish_json("md.candles", "candle", {**candle, "resolution": "5m"})
        await bus.publish_json("md.candles", "candle", {**candle, "is_mark": True})
        await bus.publish_json("md.candles", "candle", {**candle, "symbol": "ETHUSD"})
        candles, marks = [], []
        while not candles or not marks or marks[-1]["price"] != "50002":
            ev = await recv(ws)
            if ev["type"] == "event":
                (candles if ev["stream"] == "md.candles" else marks).append(ev["data"])
        await asyncio.sleep(1.2)
        # only the subscribed candle; marks are coalesced (at most one flush per second)
        assert candles == [candle]
        # a multi-chart subscribes to several charts at once: each one's candles come
        subs = [{"symbol": "BTCUSD", "resolution": "5m"}, {"symbol": "ETHUSD", "resolution": "1m"}]
        await ws.send(jsonx.dumps({"type": "candles", "subs": subs}))
        await asyncio.sleep(0.2)
        await bus.publish_json("md.candles", "candle", candle)  # no longer watched
        await bus.publish_json("md.candles", "candle", {**candle, "resolution": "5m"})
        await bus.publish_json("md.candles", "candle", {**candle, "symbol": "ETHUSD"})
        got = []
        while len(got) < 2:
            ev = await recv(ws)
            if ev["type"] == "event" and ev["stream"] == "md.candles":
                got.append((ev["data"]["symbol"], ev["data"]["resolution"]))
        assert got == [("BTCUSD", "5m"), ("ETHUSD", "1m")]
        assert len(marks) <= 2
        # unsubscribe: candles stop, marks continue
        await ws.send(jsonx.dumps({"type": "candles", "symbol": None}).decode())
        await asyncio.sleep(0.2)
        await bus.publish_json("md.candles", "candle", candle)
        await bus.publish_json("md.mark_price", "mark_price", {"symbol": "ETHUSD", "price": "3"})
        ev = await recv(ws)
        while ev["type"] != "event":
            ev = await recv(ws)
        assert ev["stream"] == "md.mark_price"
