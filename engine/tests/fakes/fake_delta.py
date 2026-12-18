"""In-memory fake of the Delta India REST API, enough for Execution / Reconciliation tests.

Plug it into DeltaClient(transport=FakeDelta()). Behaviour modelled on docs.delta.exchange:
market orders fill immediately at the mark price, limit orders rest, reduce_only can never
increase a position, client_order_id is unique among open orders, the heartbeat dead-man
cancels every open order when it is not acknowledged within its TTL.

Fault injection: `fake.faults.append(("POST", "/v2/orders", mode))` where mode is one of
  "timeout_after_accept"  order is placed, then the response is lost (ReadTimeout)
  "timeout_before"        the request never arrives (ConnectTimeout)
  "500_after_accept"      order is placed, response is a 502
  "reject:<code>"         HTTP 400 with that error code, nothing placed
"""

from __future__ import annotations

import itertools
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from engine.common import jsonx

PRODUCTS = [
    {"id": 84, "symbol": "BTCUSD", "tick_size": "0.1", "contract_value": "0.001",
     "notional_type": "vanilla", "contract_type": "perpetual_futures", "state": "live"},
    {"id": 1699, "symbol": "ETHUSD", "tick_size": "0.01", "contract_value": "0.01",
     "notional_type": "vanilla", "contract_type": "perpetual_futures", "state": "live"},
]  # fmt: skip


def _iso() -> str:
    """The live demo API returns ISO 8601 order timestamps (the docs show µs strings)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeDelta(httpx.AsyncBaseTransport):
    def __init__(self, marks: dict[str, Decimal] | None = None) -> None:
        self.products = {p["symbol"]: p for p in PRODUCTS}
        self.by_id = {p["id"]: p for p in PRODUCTS}
        self.marks = marks or {"BTCUSD": Decimal(50000), "ETHUSD": Decimal(3000)}
        self.orders: dict[int, dict[str, Any]] = {}
        self.positions: dict[str, int] = {}
        self.leverage: dict[int, str] = {}
        self.balance = Decimal(1000)
        self.upnl: dict[str, Decimal] = {}
        self.ids = itertools.count(1000)
        self.calls: list[tuple[str, str, Any]] = []
        self.faults: list[tuple[str, str, str]] = []
        self.heartbeat: dict[str, Any] | None = None
        self.heartbeat_expires_at: float | None = None
        self.deadman_cancels = 0
        self.unsigned_requests = 0
        self.fills: list[dict[str, Any]] = []  # REST shape of GET /v2/fills
        # Live demo behaviour: DELETE /v2/orders/all with no filter says success, cancels nothing.
        self.blanket_cancel_noop = True

    # ------------------------------------------------------------- helpers for tests

    def placed(self) -> list[dict[str, Any]]:
        return [b for m, p, b in self.calls if m == "POST" and p == "/v2/orders"]

    def open_orders(self) -> list[dict[str, Any]]:
        return [o for o in self.orders.values() if o["state"] == "open"]

    def check_heartbeat(self, now: float | None = None) -> bool:
        """Expire the heartbeat if its TTL has passed. Returns True if it fired."""
        now = time.monotonic() if now is None else now
        if self.heartbeat_expires_at is not None and now > self.heartbeat_expires_at:
            n = self._cancel_all(None)
            self.deadman_cancels += n
            self.heartbeat_expires_at = None
            return True
        return False

    def external_order(self, symbol: str, side: str, size: int, price: str) -> dict[str, Any]:
        """An order placed outside the platform (e.g. on the Delta web UI)."""
        return self._new_order({"product_symbol": symbol, "side": side, "size": size,
                                "order_type": "limit_order", "limit_price": price})  # fmt: skip

    # ------------------------------------------------------------- transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = jsonx.loads(request.content) if request.content else None
        if "signature" not in request.headers and path not in ("/v2/products",):
            self.unsigned_requests += 1
        self.calls.append((method, path, body))
        fault = next((f for f in self.faults if f[0] == method and f[1] == path), None)
        if fault is not None:
            self.faults.remove(fault)
            mode = fault[2]
            if mode == "timeout_before":
                raise httpx.ConnectTimeout("fake: never arrived", request=request)
            if mode.startswith("reject:"):
                return self._err(400, mode.split(":", 1)[1])
            status, result = self._route(method, path, request, body)
            if mode == "timeout_after_accept":
                raise httpx.ReadTimeout("fake: response lost", request=request)
            if mode == "500_after_accept":
                return self._err(502, "bad_gateway")
            return self._ok(result) if status == 200 else self._err(status, str(result))
        status, result = self._route(method, path, request, body)
        if status != 200:
            return self._err(status, str(result))
        if isinstance(result, tuple):  # (rows, meta)
            return self._ok(result[0], meta=result[1])
        return self._ok(result)

    @staticmethod
    def _ok(result: Any, meta: dict[str, Any] | None = None) -> httpx.Response:
        env: dict[str, Any] = {"success": True, "result": result}
        if meta is not None:
            env["meta"] = meta
        return httpx.Response(200, content=jsonx.dumps(env, default=str))

    @staticmethod
    def _err(status: int, code: str) -> httpx.Response:
        return httpx.Response(
            status, content=jsonx.dumps({"success": False, "error": {"code": code}})
        )

    def _route(self, method: str, path: str, req: httpx.Request, body: Any) -> tuple[int, Any]:
        q = dict(req.url.params)
        if method == "GET" and path == "/v2/products":
            return 200, (list(self.products.values()), {"after": None})
        if method == "GET" and path == "/v2/orders":
            states = set((q.get("states") or "open,pending").split(","))
            return 200, ([o for o in self.orders.values() if o["state"] in states],
                         {"after": None})  # fmt: skip
        if m := re.fullmatch(r"/v2/orders/client_order_id/(\w+)", path):
            o = next((o for o in self.orders.values() if o.get("client_order_id") == m[1]), None)
            return (200, o) if o else (404, "not_found")
        if m := re.fullmatch(r"/v2/orders/(\d+)", path):
            o = self.orders.get(int(m[1]))
            return (200, o) if o else (404, "not_found")
        if method == "POST" and path == "/v2/orders":
            return self._place(body)
        if method == "POST" and path == "/v2/orders/bracket":
            return self._position_bracket(body)
        if method == "PUT" and path == "/v2/orders":
            return self._edit(body)
        if method == "DELETE" and path == "/v2/orders":
            return self._cancel(body)
        if method == "DELETE" and path == "/v2/orders/all":
            pid = (body or {}).get("product_id")
            if pid is not None or not self.blanket_cancel_noop:
                self._cancel_all(pid)
            return 200, {}
        if path == "/v2/fills":
            return 200, list(self.fills)
        if path == "/v2/positions/margined":
            return 200, [self._position_row(s, n) for s, n in self.positions.items() if n]
        if path == "/v2/wallet/balances":
            return 200, [{"asset_symbol": "USD", "balance": str(self.balance),
                          "available_balance": str(self.balance)}]  # fmt: skip
        if m := re.fullmatch(r"/v2/products/(\d+)/orders/leverage", path):
            self.leverage[int(m[1])] = body["leverage"]
            return 200, {"leverage": body["leverage"], "product_id": int(m[1])}
        if path == "/v2/heartbeat/create":
            self.heartbeat = body
            return 200, {"heartbeat_id": body["heartbeat_id"], "status": "created"}
        if method == "POST" and path == "/v2/heartbeat":
            if not self.heartbeat or body["heartbeat_id"] != self.heartbeat["heartbeat_id"]:
                return 400, "heartbeat_not_found"
            ttl = int(body["ttl"])
            self.heartbeat_expires_at = None if ttl == 0 else time.monotonic() + ttl / 1000
            return 200, {"process_enabled": "true", "heartbeat_timestamp": str(time.time())}
        return 404, f"fake: no route {method} {path}"

    # ------------------------------------------------------------- exchange logic

    def _product(self, body: dict[str, Any]) -> dict[str, Any] | None:
        if body.get("product_id") is not None:
            return self.by_id.get(int(body["product_id"]))
        return self.products.get(body.get("product_symbol", ""))

    def _new_order(self, body: dict[str, Any]) -> dict[str, Any]:
        prod = self._product(body)
        assert prod is not None
        now_us = _iso()
        o = {
            "id": next(self.ids), "product_id": prod["id"], "product_symbol": prod["symbol"],
            "client_order_id": body.get("client_order_id"), "side": body["side"],
            "size": int(body["size"]), "unfilled_size": int(body["size"]),
            "order_type": body.get("order_type", "limit_order"),
            "stop_order_type": body.get("stop_order_type"),
            "limit_price": body.get("limit_price"), "stop_price": body.get("stop_price"),
            "reduce_only": bool(body.get("reduce_only")), "post_only": bool(body.get("post_only")),
            "time_in_force": body.get("time_in_force", "gtc"), "state": "open",
            "average_fill_price": None, "cancellation_reason": None,
            "created_at": now_us, "updated_at": now_us,
        }  # fmt: skip
        self.orders[o["id"]] = o
        return o

    def _place(self, body: dict[str, Any]) -> tuple[int, Any]:
        prod = self._product(body)
        if prod is None:
            return 400, "invalid_product"
        coid = body.get("client_order_id")
        if coid and any(o.get("client_order_id") == coid for o in self.open_orders()):
            return 400, "duplicate_client_order_id"
        sym, side, size = prod["symbol"], body["side"], int(body["size"])
        pos = self.positions.get(sym, 0)
        if body.get("reduce_only"):
            if pos == 0 or (pos > 0) == (side == "buy"):
                return 400, "reduce_only_violation"
            size = min(size, abs(pos))
            body = {**body, "size": size}
        o = self._new_order(body)
        if body.get("order_type") == "market_order" and not body.get("stop_order_type"):
            self._fill(o, self.marks[sym])
        return 200, dict(o)

    def _position_bracket(self, body: dict[str, Any]) -> tuple[int, Any]:
        prod = self._product(body)
        if prod is None:
            return 400, "invalid_product"
        pos = self.positions.get(prod["symbol"], 0)
        if pos == 0:
            return 400, "no_position"
        if any(o.get("bracket_order") and o["product_id"] == prod["id"]
               for o in self.open_orders()):  # fmt: skip
            return 400, "bracket_order_already_exists"
        side = "sell" if pos > 0 else "buy"
        for key, stype in (("stop_loss_order", "stop_loss_order"),
                           ("take_profit_order", "take_profit_order")):  # fmt: skip
            leg = body.get(key)
            if leg:
                o = self._new_order({"product_id": prod["id"], "side": side, "size": abs(pos),
                                     "order_type": leg.get("order_type", "market_order"),
                                     "stop_order_type": stype, "stop_price": leg["stop_price"],
                                     "reduce_only": True})  # fmt: skip
                o["state"] = "pending"
                o["bracket_order"] = True
        return 200, {}

    def _fill(self, o: dict[str, Any], price: Decimal) -> None:
        sign = 1 if o["side"] == "buy" else -1
        self.positions[o["product_symbol"]] = self.positions.get(o["product_symbol"], 0) + (
            sign * o["unfilled_size"]
        )
        self.fills.append(
            {"id": f"{next(self.ids):032x}", "product_symbol": o["product_symbol"],
             "product_id": o["product_id"], "order_id": str(o["id"]), "side": o["side"],
             "size": str(o["unfilled_size"]), "price": str(price), "role": "taker",
             "fill_type": "normal", "commission": "0", "created_at": _iso(),
             "meta_data": {"new_position": {"size": self.positions[o["product_symbol"]]}}}
        )  # fmt: skip
        o.update(unfilled_size=0, state="closed", average_fill_price=str(price),
                 updated_at=_iso())  # fmt: skip

    def _edit(self, body: dict[str, Any]) -> tuple[int, Any]:
        o = self.orders.get(int(body["id"]))
        if o is None or o["state"] != "open":
            return 400, "order_not_open"
        filled = o["size"] - o["unfilled_size"]
        o["size"] = int(body["size"])
        o["unfilled_size"] = o["size"] - filled
        for k in ("limit_price", "stop_price"):
            if k in body:
                o[k] = body[k]
        o["updated_at"] = _iso()
        return 200, dict(o)

    def _cancel(self, body: dict[str, Any]) -> tuple[int, Any]:
        if "id" in body:
            o = self.orders.get(int(body["id"]))
        else:
            coid = body.get("client_order_id")
            o = next((o for o in self.open_orders() if o.get("client_order_id") == coid), None)
        if o is None or o["state"] != "open":
            return 400, "order_not_open"
        o.update(state="cancelled", cancellation_reason="cancelled_by_user",
                 updated_at=_iso())  # fmt: skip
        return 200, dict(o)

    def _cancel_all(self, product_id: int | None) -> int:
        n = 0
        for o in self.open_orders():
            if product_id is None or o["product_id"] == int(product_id):
                o.update(state="cancelled", cancellation_reason="cancelled_by_user",
                         updated_at=_iso())  # fmt: skip
                n += 1
        return n

    def _position_row(self, sym: str, size: int) -> dict[str, Any]:
        prod = self.products[sym]
        mark = self.marks[sym]
        liq = mark * (Decimal("0.9") if size > 0 else Decimal("1.1"))
        return {"product_id": prod["id"], "product_symbol": sym, "size": size,
                "entry_price": str(mark), "mark_price": str(mark),
                "liquidation_price": str(liq), "margin": "10",
                "unrealized_pnl": str(self.upnl.get(sym, 0)),
                "realized_pnl": "0"}  # fmt: skip
