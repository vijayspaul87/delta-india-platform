"""Async Delta Exchange India REST client.

Signing is byte-compatible with the official `delta-rest-client` (see signing.py). We use our
own async transport (httpx) so agents never block the event loop.

Safety rules enforced in code, not convention:
- Any path containing "withdraw" is refused outright (PLAN.md §0).
- Any non-GET request requires credentials of kind TRADE. Only the Execution agent can load
  those (secrets.load_delta_credentials enforces the role).
- Only GET requests are retried automatically. State-changing requests are never resent here;
  idempotent order submission (client order IDs) belongs to the Execution agent (Phase 3).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

import httpx

from engine.common import jsonx
from engine.common.clock import Clock, SystemClock
from engine.common.config import Settings
from engine.common.delta.errors import (
    AuthRequiredError,
    DeltaAPIError,
    ForbiddenEndpointError,
    RateLimitedError,
    TradePermissionError,
)
from engine.common.delta.signing import auth_headers, body_string, query_string
from engine.common.ratelimit import DELTA_RATE_LIMITS, WeightedRateLimiter
from engine.common.secrets import DeltaCredentials, KeyKind

log = logging.getLogger(__name__)

_FORBIDDEN = re.compile(r"withdraw", re.IGNORECASE)
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class DeltaClient:
    def __init__(
        self,
        base_url: str,
        credentials: DeltaCredentials | None = None,
        *,
        limiter: WeightedRateLimiter | None = None,
        clock: Clock | None = None,
        timeout_s: float = 6.0,
        user_agent: str = "delta-india-platform/0.1",
        max_get_retries: int = 3,
        backoff_base_s: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._creds = credentials
        self._clock = clock or SystemClock()
        self.limiter = limiter or WeightedRateLimiter(DELTA_RATE_LIMITS, self._clock)
        self._max_get_retries = max_get_retries
        self._backoff_base_s = backoff_base_s
        self._http = httpx.AsyncClient(
            timeout=timeout_s,
            headers={"User-Agent": user_agent, "Content-Type": "application/json"},
            transport=transport,
        )

    @classmethod
    def from_settings(
        cls, settings: Settings, credentials: DeltaCredentials | None = None, **kw: Any
    ) -> DeltaClient:
        return cls(
            settings.delta_rest_url,
            credentials,
            timeout_s=settings.http_timeout_s,
            user_agent=settings.user_agent,
            **kw,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> DeltaClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ core

    def _check_allowed(self, method: str, path: str, auth: bool) -> None:
        if _FORBIDDEN.search(path):
            raise ForbiddenEndpointError(f"{path} is never allowed (withdrawals are disabled)")
        if method != "GET":
            if self._creds is None or self._creds.kind is not KeyKind.TRADE:
                raise TradePermissionError(f"{method} {path} requires the trade key")
        if auth and self._creds is None:
            raise AuthRequiredError(f"{method} {path} needs credentials")

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        body: Any | None = None,
        auth: bool = False,
    ) -> Any:
        """Send a request and return the `result` field of the Delta envelope."""
        return (await self.request_envelope(method, path, query=query, body=body, auth=auth))[
            "result"
        ]

    async def request_envelope(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        body: Any | None = None,
        auth: bool = False,
    ) -> dict[str, Any]:
        method = method.upper()
        if not path.startswith("/"):
            raise ValueError("path must start with '/'")
        self._check_allowed(method, path, auth)

        qs = query_string(query)
        payload = body_string(body)
        weight = self.limiter.config.weight_for(method, path)
        attempts = self._max_get_retries + 1 if method == "GET" else 1

        for attempt in range(attempts):
            await self.limiter.acquire(weight)
            headers: dict[str, str] = {}
            if auth:
                assert self._creds is not None
                # Re-sign on every attempt: the signature embeds a timestamp.
                headers = auth_headers(
                    self._creds.api_key,
                    self._creds.api_secret,
                    method,
                    path,
                    qs,
                    payload,
                    self._clock.time(),
                )
            try:
                resp = await self._http.request(
                    method,
                    self.base_url + path + qs,  # send exactly the query string we signed
                    content=payload.encode() if payload else None,
                    headers=headers,
                )
            except httpx.TransportError as e:
                if attempt + 1 < attempts:
                    await self._backoff(attempt, f"transport error: {type(e).__name__}", path)
                    continue
                raise

            if resp.status_code == 429:
                # Applies to every caller sharing this limiter, retried or not.
                self.limiter.block_for(self._rate_limit_reset_s(resp, attempt))
            if resp.status_code in _RETRYABLE_STATUS and attempt + 1 < attempts:
                if resp.status_code != 429:  # for 429 the limiter already waits
                    await self._backoff(attempt, f"HTTP {resp.status_code}", path)
                continue
            return self._parse(resp, path)

        raise AssertionError("unreachable")

    def _rate_limit_reset_s(self, resp: httpx.Response, attempt: int) -> float:
        """X-RATE-LIMIT-RESET is milliseconds until the quota window resets (Delta docs)."""
        raw = resp.headers.get("x-rate-limit-reset")
        try:
            reset_s = float(raw) / 1000.0 if raw is not None else None
        except ValueError:
            reset_s = None
        if reset_s is None or reset_s < 0:
            reset_s = self._backoff_delay(attempt)
        log.warning("delta rate limited", extra={"reset_s": round(reset_s, 3)})
        return min(reset_s, 300.0) + 0.1

    def _backoff_delay(self, attempt: int) -> float:
        return float(min(self._backoff_base_s * (2**attempt), 30.0))

    async def _backoff(self, attempt: int, reason: str, path: str) -> None:
        delay = self._backoff_delay(attempt)
        log.warning("delta request retry", extra={"path": path, "reason": reason, "delay": delay})
        await self._clock.sleep(delay)

    @staticmethod
    def _parse(resp: httpx.Response, path: str) -> dict[str, Any]:
        try:
            data = jsonx.loads(resp.content) if resp.content else {}
        except jsonx.JSONDecodeError:
            data = {"success": False, "error": {"code": "non_json_response"}}
        if not isinstance(data, dict):
            data = {"success": False, "error": {"code": "unexpected_shape"}}
        if resp.status_code == 429:
            raise RateLimitedError(429, data.get("error"), path)
        if resp.status_code >= 400 or not data.get("success", False):
            raise DeltaAPIError(resp.status_code, data.get("error"), path)
        return data

    async def paginate(
        self,
        path: str,
        query: Mapping[str, Any] | None = None,
        *,
        auth: bool = False,
        page_size: int = 100,
        max_pages: int = 1000,
    ) -> list[dict[str, Any]]:
        """Follow Delta's cursor pagination (meta.after) and return all rows."""
        rows: list[dict[str, Any]] = []
        q: dict[str, Any] = dict(query or {})
        q["page_size"] = page_size
        for _ in range(max_pages):
            env = await self.request_envelope("GET", path, query=q, auth=auth)
            rows.extend(env.get("result") or [])
            after = (env.get("meta") or {}).get("after")
            if not after:
                return rows
            q["after"] = after
        raise RuntimeError(f"pagination for {path} exceeded {max_pages} pages")

    # --------------------------------------------------------- read endpoints
    # Paths confirmed against official delta-rest-client v1.0.14.

    async def get_products(self, query: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        return await self.paginate("/v2/products", query)

    async def get_product(self, product_id_or_symbol: int | str) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("GET", f"/v2/products/{product_id_or_symbol}")
        return result

    async def get_tickers(self, query: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        return list(await self.request("GET", "/v2/tickers", query=query))

    async def get_ticker(self, symbol: str) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("GET", f"/v2/tickers/{symbol}")
        return result

    async def get_l2_orderbook(self, symbol: str) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("GET", f"/v2/l2orderbook/{symbol}")
        return result

    async def get_wallet_balances(self) -> list[dict[str, Any]]:
        return list(await self.request("GET", "/v2/wallet/balances", auth=True))

    async def get_candles(
        self, symbol: str, resolution: str, start_s: int, end_s: int
    ) -> list[dict[str, Any]]:
        """OHLC candles, max 2000 per call. Rows: time (candle start, epoch s), open, high,
        low, close, volume. Delta returns newest first and includes the still-open candle."""
        q = {"resolution": resolution, "symbol": symbol, "start": start_s, "end": end_s}
        return list(await self.request("GET", "/v2/history/candles", query=q))

    # -------------------------------------------------- private read endpoints

    async def get_open_orders(self) -> list[dict[str, Any]]:
        return await self.paginate("/v2/orders", {"states": "open,pending"}, auth=True)

    async def get_fills(self, start_time_us: int | None = None) -> list[dict[str, Any]]:
        """GET /v2/fills (docs.delta.exchange "Get user fills"): newest first, cursor paginated;
        start_time in epoch microseconds."""
        query = {"start_time": start_time_us} if start_time_us else {}
        return await self.paginate("/v2/fills", query, auth=True)

    async def get_positions(self) -> list[dict[str, Any]]:
        return list(await self.request("GET", "/v2/positions/margined", auth=True))

    async def get_order(self, order_id: int) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("GET", f"/v2/orders/{order_id}", auth=True)
        return result

    async def get_order_by_client_oid(self, client_order_id: str) -> dict[str, Any] | None:
        """None if no order has this client_order_id (HTTP 404)."""
        try:
            result: dict[str, Any] = await self.request(
                "GET", f"/v2/orders/client_order_id/{client_order_id}", auth=True
            )
        except DeltaAPIError as e:
            if e.status == 404:
                return None
            raise
        return result

    # ------------------------------------------------ trading (trade key only)
    # Paths and bodies from docs.delta.exchange (Orders, Heartbeat Management), 2026-12-10.

    async def place_order(self, body: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("POST", "/v2/orders", body=body, auth=True)
        return result

    async def edit_order(self, body: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("PUT", "/v2/orders", body=body, auth=True)
        return result

    async def cancel_order(self, body: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = await self.request("DELETE", "/v2/orders", body=body, auth=True)
        return result

    async def cancel_all_orders(self, product_id: int | None = None) -> None:
        body: dict[str, Any] = {} if product_id is None else {"product_id": product_id}
        await self.request_envelope("DELETE", "/v2/orders/all", body=body, auth=True)

    async def place_position_bracket(self, body: dict[str, Any]) -> dict[str, Any]:
        """Stop-loss / take-profit for the whole open position of one product (POST
        /v2/orders/bracket; one bracket per position; size not sent: it closes all)."""
        return await self.request_envelope("POST", "/v2/orders/bracket", body=body, auth=True)

    async def set_leverage(self, product_id: int, leverage: str) -> dict[str, Any]:
        result: dict[str, Any] = await self.request(
            "POST", f"/v2/products/{product_id}/orders/leverage",
            body={"leverage": leverage}, auth=True,
        )  # fmt: skip
        return result

    async def create_heartbeat(self, body: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = await self.request(
            "POST", "/v2/heartbeat/create", body=body, auth=True
        )
        return result

    async def ack_heartbeat(self, heartbeat_id: str, ttl_ms: int) -> dict[str, Any]:
        result: dict[str, Any] = await self.request(
            "POST", "/v2/heartbeat", body={"heartbeat_id": heartbeat_id, "ttl": ttl_ms}, auth=True
        )
        return result
