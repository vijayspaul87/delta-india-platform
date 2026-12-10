"""WS /stream through a real uvicorn server (ASGITransport can't do websockets)."""

import asyncio
import contextlib
import socket

import orjson
import pytest
import uvicorn
import websockets

from api.tests.conftest import ORIGIN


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
    return orjson.loads(await asyncio.wait_for(ws.recv(), 5))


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
