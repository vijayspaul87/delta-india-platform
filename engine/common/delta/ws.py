"""Delta Exchange WebSocket connection with heartbeat watchdog, auth and auto-reconnect.

Protocol (docs.delta.exchange "Websocket Feed", read 2026-12-10):
- Separate public and private endpoints (see config.DELTA_INDIA_WS_URLS).
- Send {"type": "enable_heartbeat"}; the server then sends {"type": "heartbeat"} periodically.
  If nothing arrives for 35 s the connection is presumed dead and we reconnect.
- Private auth: {"type": "key-auth", "payload": {"api-key", "signature", "timestamp"}} where
  signature = HMAC_SHA256(secret, "GET" + timestamp + "/live"), timestamp in epoch seconds,
  valid for 5 s. Reply: {"type": "key-auth", "success": bool, "status": ..., "message": ...}.
- Subscribe: {"type": "subscribe", "payload": {"channels": [{"name", "symbols"}]}}; the
  server replies with {"type": "subscriptions", ...} listing channels (errors per channel).
- Max 150 connections per 5 minutes per IP; beyond that the handshake gets HTTP 429 and
  clients should wait 5-10 minutes. The server drops idle connections after 60 s.

After every (re)connect the `on_connected` hook runs before any further messages are read, so
agents can fetch a REST snapshot before trusting deltas again (PLAN.md §4.1).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus

from engine.common import jsonx
from engine.common.clock import Clock, SystemClock
from engine.common.delta.errors import DeltaError
from engine.common.delta.signing import sign
from engine.common.secrets import DeltaCredentials

log = logging.getLogger(__name__)

MessageHandler = Callable[[dict[str, Any]], Awaitable[None]]
Hook = Callable[[], Awaitable[None]]
DisconnectHook = Callable[[str], Awaitable[None]]

_CONTROL_TYPES = {"heartbeat", "pong"}


class WsAuthError(DeltaError):
    pass


class HeartbeatTimeoutError(DeltaError):
    pass


class ResyncFailedError(DeltaError):
    pass


def ws_auth_message(creds: DeltaCredentials, epoch_seconds: float) -> dict[str, Any]:
    ts = str(int(epoch_seconds))
    return {
        "type": "key-auth",
        "payload": {
            "api-key": creds.api_key,
            "signature": sign(creds.api_secret, "GET", ts, "/live", "", ""),
            "timestamp": ts,
        },
    }


class DeltaWebSocket:
    def __init__(
        self,
        url: str,
        *,
        name: str,
        channels: list[dict[str, Any]],
        on_message: MessageHandler,
        on_connected: Hook | None = None,
        on_disconnected: DisconnectHook | None = None,
        credentials: DeltaCredentials | None = None,
        clock: Clock | None = None,
        heartbeat_timeout_s: float = 35.0,
        auth_timeout_s: float = 10.0,
        backoff_base_s: float = 1.0,
        backoff_max_s: float = 60.0,
        max_connects_per_window: int = 30,
        connect_window_s: float = 300.0,
        rate_limited_wait_s: float = 420.0,
        user_agent: str = "delta-india-platform/0.1",
        open_timeout_s: float = 10.0,
    ) -> None:
        self.url = url
        self.name = name
        self.channels = [dict(c) for c in channels]
        self._on_message = on_message
        self._on_connected = on_connected
        self._on_disconnected = on_disconnected
        self._creds = credentials
        self._clock = clock or SystemClock()
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self.auth_timeout_s = auth_timeout_s
        self.backoff_base_s = backoff_base_s
        self.backoff_max_s = backoff_max_s
        self.max_connects_per_window = max_connects_per_window
        self.connect_window_s = connect_window_s
        self.rate_limited_wait_s = rate_limited_wait_s
        self.user_agent = user_agent
        self.open_timeout_s = open_timeout_s

        self._ws: ClientConnection | None = None
        self._stopping = asyncio.Event()
        self._connect_times: deque[float] = deque()
        self.connected = False
        self.connect_count = 0
        self.subscription_errors: dict[str, str] = {}
        self.last_message_monotonic: float | None = None

    # ------------------------------------------------------------- public API

    async def run(self) -> None:
        """Connect and keep reconnecting until stop() is called."""
        attempt = 0
        while not self._stopping.is_set():
            await self._respect_connect_budget()
            reason = "closed"
            wait: float | None = None
            try:
                async with connect(
                    self.url,
                    user_agent_header=self.user_agent,
                    open_timeout=self.open_timeout_s,
                    max_size=2**24,
                ) as ws:
                    self._ws = ws
                    self.connect_count += 1
                    await self._handshake(ws)
                    self.connected = True
                    attempt = 0
                    log.info("ws connected", extra={"ws": self.name, "n": self.connect_count})
                    if self._on_connected:
                        try:
                            await self._on_connected()
                        except Exception as e:
                            # Resync failed: we can't trust deltas, so drop and retry.
                            log.exception("ws on_connected hook failed", extra={"ws": self.name})
                            raise ResyncFailedError(str(e)) from e
                    await self._recv_loop(ws)
            except InvalidStatus as e:
                status = e.response.status_code
                reason = f"handshake HTTP {status}"
                if status == 429:
                    wait = self.rate_limited_wait_s
            except WsAuthError as e:
                reason = f"auth failed: {e}"
                wait = self.backoff_max_s  # do not hammer auth
                log.critical("ws auth failed", extra={"ws": self.name, "error": str(e)})
            except HeartbeatTimeoutError:
                reason = "heartbeat timeout"
            except ResyncFailedError as e:
                reason = f"resync failed: {e}"
            except (OSError, ConnectionClosed, InvalidHandshake, TimeoutError) as e:
                reason = f"{type(e).__name__}: {e}"
            finally:
                was_connected = self.connected
                self.connected = False
                self._ws = None
            if self._stopping.is_set():
                break
            log.warning("ws disconnected", extra={"ws": self.name, "reason": reason})
            if self._on_disconnected:
                try:
                    await self._on_disconnected(reason)
                except Exception:
                    log.exception("ws on_disconnected hook failed", extra={"ws": self.name})
            if wait is None:
                wait = self._backoff(attempt)
                attempt = 0 if was_connected else attempt + 1
            await self._sleep_unless_stopped(wait)

    async def force_reconnect(self) -> None:
        """Drop the current connection (if any): the run loop records the outage, reconnects
        and resyncs as after any disconnect. Used after the machine slept."""
        ws = self._ws
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()

    async def stop(self) -> None:
        self._stopping.set()
        ws = self._ws
        if ws is not None:
            await ws.close()

    async def send(self, msg: dict[str, Any]) -> None:
        if self._ws is None:
            raise ConnectionError(f"{self.name}: not connected")
        await self._ws.send(jsonx.dumps(msg).decode())

    async def resubscribe(self, channel: str, symbols: list[str]) -> None:
        """Unsubscribe then subscribe again, e.g. to get a fresh order book snapshot."""
        chans = [{"name": channel, "symbols": symbols}]
        await self.send({"type": "unsubscribe", "payload": {"channels": chans}})
        await self.send({"type": "subscribe", "payload": {"channels": chans}})

    # -------------------------------------------------------------- internals

    def _backoff(self, attempt: int) -> float:
        base = float(min(self.backoff_base_s * 2.0**attempt, self.backoff_max_s))
        return base * (0.5 + random.random() / 2)  # noqa: S311 - jitter, not crypto

    async def _sleep_unless_stopped(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stopping.wait(), timeout=seconds)

    async def _respect_connect_budget(self) -> None:
        now = self._clock.monotonic()
        while self._connect_times and self._connect_times[0] <= now - self.connect_window_s:
            self._connect_times.popleft()
        if len(self._connect_times) >= self.max_connects_per_window:
            wait = self._connect_times[0] + self.connect_window_s - now
            log.error("ws connect budget exhausted", extra={"ws": self.name, "wait_s": wait})
            await self._sleep_unless_stopped(wait)
        self._connect_times.append(self._clock.monotonic())

    async def _recv(self, ws: ClientConnection, wait_s: float) -> dict[str, Any]:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=wait_s)
        except TimeoutError:
            raise HeartbeatTimeoutError(f"no message for {wait_s}s") from None
        self.last_message_monotonic = self._clock.monotonic()
        msg = jsonx.loads(raw)
        return msg if isinstance(msg, dict) else {"type": "_unknown", "data": msg}

    async def _handshake(self, ws: ClientConnection) -> None:
        await ws.send(jsonx.dumps({"type": "enable_heartbeat"}).decode())
        if self._creds is not None:
            await ws.send(jsonx.dumps(ws_auth_message(self._creds, self._clock.time())).decode())
            while True:
                msg = await self._recv(ws, self.auth_timeout_s)
                if msg.get("type") == "key-auth":
                    if not msg.get("success"):
                        raise WsAuthError(f"{msg.get('status')}: {msg.get('message')}")
                    break
                await self._dispatch(msg)
        if self.channels:
            sub = {"type": "subscribe", "payload": {"channels": self.channels}}
            await ws.send(jsonx.dumps(sub).decode())

    async def _recv_loop(self, ws: ClientConnection) -> None:
        while not self._stopping.is_set():
            await self._dispatch(await self._recv(ws, self.heartbeat_timeout_s))

    async def _dispatch(self, msg: dict[str, Any]) -> None:
        t = msg.get("type")
        if t in _CONTROL_TYPES:
            return
        if t == "subscriptions":
            for ch in msg.get("channels") or []:
                if ch.get("error"):
                    self.subscription_errors[str(ch.get("name"))] = str(ch["error"])
                    log.error("ws subscription error", extra={"ws": self.name, "channel": ch})
            return
        try:
            await self._on_message(msg)
        except Exception:
            # One bad message must not kill the feed; it is logged with the channel type.
            log.exception("ws handler failed", extra={"ws": self.name, "type": t})
