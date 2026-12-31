"""Execution agent (PLAN.md §4.5): the ONLY component that holds the trade key.

- Consumes trade.approved (intents the Risk agent approved) and trade.control (kill switch).
- Exactly one submit per intent: status approved -> submitting is a single-winner DB update.
- Never resends on an uncertain outcome (timeout, 5xx, crash mid-request). It looks the order
  up by client_order_id instead; if it still cannot tell, the intent is marked `unknown` and
  reconciliation settles it. A resend could double the order; a lookup cannot.
- Dead-man switches:
    exchange  Delta heartbeat (cancel_orders when not acknowledged within the TTL). Acks stop
              if this agent hangs, crashes, loses the network, or loses the Redis bus.
              A planned stop (update, restart) switches it off first, so resting orders and
              stop-losses stay on Delta; the next start switches it on again.
    local     if the bus is unreachable for `local_deadman_s`, cancel all orders via REST.
- Kill switch: cancel all orders, then close every position with reduce-only market orders.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from decimal import Decimal
from typing import Any

import asyncpg
import httpx

from engine.common.bus import RedisBus
from engine.common.delta.client import DeltaClient
from engine.common.delta.errors import DeltaAPIError
from engine.common.products import ProductCache
from engine.common.trading.audit import audit
from engine.common.trading.intents import IntentRecord, IntentStore
from engine.common.trading.killswitch import flatten_done, get_kill_state
from engine.common.trading.models import (
    Action,
    CancelParams,
    ClosePositionParams,
    ModifyParams,
    OrderIntent,
    PlaceParams,
    PositionBracketParams,
    SetLeverageParams,
    Status,
)
from engine.common.trading.orders import CannotSplit, close_body, edit_body, place_body
from engine.common.trading.risk import RISK_REDUCING
from engine.common.trading.state import upsert_order
from engine.common.trading.streams import ALERTS, APPROVED, CONTROL, EXECUTION_GROUP, OUTCOMES

KILL_POLL_S = 10.0  # how often the database is asked whether a flatten is wanted
STOP_WAIT_S = 5.0  # a planned stop: longest wait for the last heartbeat, then for Delta
HEARTBEAT_S = 10.0  # often, so a crash leaves nearly the whole TTL to come back
BUS_PING_S = 3.0  # how often the bus is asked "are you there" (the local dead-man's clock)

log = logging.getLogger(__name__)
AGENT = "execution"

DEFAULT_DEADMAN_CONTRACT_TYPES = [
    "perpetual_futures",
    "futures",
    "call_options",
    "put_options",
    "move_options",
]


class UncertainOutcomeError(Exception):
    """The request may or may not have reached the exchange."""


def _order_summary(o: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "client_order_id", "product_symbol", "side", "size", "unfilled_size",
            "order_type", "limit_price", "stop_price", "state", "average_fill_price")  # fmt: skip
    return {k: o.get(k) for k in keys if k in o}


def _derived_coid(seed: uuid.UUID, symbol: str) -> str:
    return uuid.uuid5(seed, symbol).hex


class ExecutionAgent:
    def __init__(
        self,
        pool: asyncpg.Pool,
        bus: RedisBus,
        rest: DeltaClient,
        *,
        products: ProductCache | None = None,
        consumer: str = "exec-1",
        heartbeat_id: str = "delta-india-exec",
        heartbeat_ttl_ms: int = 60_000,
        deadman_contract_types: list[str] | None = None,
        local_deadman_s: float = 60.0,
        lookup_attempts: int = 4,
        lookup_delay_s: float = 1.0,
        sweep_interval_s: float = 5.0,
        sweep_min_age_s: float = 5.0,
        approved_max_age_s: float = 60.0,
        health_interval_s: float = 5.0,
        kill_flatten_attempts: int = 3,
        kill_settle_s: float = 2.0,
    ) -> None:
        self.pool = pool
        self.bus = bus
        self.rest = rest
        self.products = products or ProductCache()
        self.intents = IntentStore(pool)
        self.consumer = consumer
        self.heartbeat_id = heartbeat_id
        self.heartbeat_ttl_ms = heartbeat_ttl_ms
        self.deadman_contract_types = deadman_contract_types or DEFAULT_DEADMAN_CONTRACT_TYPES
        self.local_deadman_s = local_deadman_s
        self.lookup_attempts = lookup_attempts
        self.lookup_delay_s = lookup_delay_s
        self.sweep_interval_s = sweep_interval_s
        self.sweep_min_age_s = sweep_min_age_s
        self.approved_max_age_s = approved_max_age_s
        self.health_interval_s = health_interval_s
        self.kill_flatten_attempts = kill_flatten_attempts
        self.kill_settle_s = kill_settle_s

        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._bus_ok_at = time.monotonic()
        self._local_deadman_fired = False
        self._flatten_wanted = False  # as last read from the kill switch
        self.deadman_registered = False
        self.deadman_error: str | None = None  # last registration failure, for the UI
        self.last_heartbeat_ack: float | None = None
        self.stats = {"done": 0, "failed": 0, "unknown": 0, "errors": 0, "kills": 0,
                      "local_deadman_fired": 0, "heartbeat_errors": 0, "expired": 0}  # fmt: skip

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ lifecycle

    async def run(self) -> None:
        if not len(self.products):
            await self.products.refresh(self.rest)
        await self.bus.ensure_group(APPROVED, EXECUTION_GROUP)
        await self.bus.ensure_group(CONTROL, EXECUTION_GROUP)
        await self.register_deadman()
        await self.recover()
        await self._kill_poll()  # a flatten asked for while we were down

        beat = asyncio.create_task(self._heartbeat_loop(), name="exec_heartbeat")
        tasks = [
            asyncio.create_task(self._consume(), name="exec_consume"),
            asyncio.create_task(self._every(1.0, self._local_deadman_check)),
            asyncio.create_task(self._every(BUS_PING_S, self._bus_ping)),
            asyncio.create_task(self._every(KILL_POLL_S, self._kill_poll)),
            asyncio.create_task(self._every(self.sweep_interval_s, self.sweep)),
            asyncio.create_task(self._every(self.health_interval_s, self._health)),
            asyncio.create_task(self._every(3600.0, self._refresh_products)),
        ]
        log.info("execution agent started", extra={"heartbeat_id": self.heartbeat_id})
        await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # the heartbeat ends by itself: an ack cut off half-way could still reach Delta after
        # the switch-off below and start the timer again
        await asyncio.wait([beat], timeout=STOP_WAIT_S)
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)
        await self.pause_deadman()
        log.info("execution agent stopped")

    async def pause_deadman(self) -> bool:
        """A planned stop must not cost the owner a stop-loss: ttl 0 disables Delta's timer
        (docs: Deadman Switch), so resting orders stay. A crash never gets here: then Delta
        cancels them after the TTL. Left on when the bus is lost or a kill is not finished."""
        if not self.deadman_registered:
            return False
        try:
            st = await asyncio.wait_for(get_kill_state(self.pool), timeout=2.0)
            self._flatten_wanted = st.active and st.flatten_wanted
        except Exception:  # the database stops too: what was read last counts
            log.warning("kill switch not readable while stopping", exc_info=True)
        lost = time.monotonic() - self._bus_ok_at >= self.local_deadman_s
        if self._flatten_wanted or self._local_deadman_fired or lost:
            log.warning("stopping with the dead-man ON", extra={"kill": self._flatten_wanted})
            return False
        error = ""
        for _ in range(3):
            try:
                await asyncio.wait_for(
                    self.rest.ack_heartbeat(self.heartbeat_id, 0), timeout=STOP_WAIT_S
                )
                log.info("exchange dead-man off for a planned stop; open orders stay")
                return True
            except Exception as e:
                error = str(e)[:300] or type(e).__name__
                log.warning("could not switch the dead-man off", exc_info=True)
                await asyncio.sleep(0.5)
        await self._alert("deadman.pause_failed", {
            "error": error, "ttl_s": self.heartbeat_ttl_ms // 1000,
            "body": "Execution stopped but Delta's timer is still on: if it is not back within"
            f" {self.heartbeat_ttl_ms // 1000} s, Delta cancels all open orders, stop-losses too."
            " Check your stops on Delta."})  # fmt: skip
        return False

    async def recover(self) -> None:
        """Intents left in `submitting` by a crash: we cannot know whether the request went
        out, so resolve them by lookup, never by resending."""
        for rec in await self.intents.in_status(Status.SUBMITTING):
            log.warning("recovering in-flight intent", extra={"intent_id": str(rec.intent.id)})
            await self._resolve_uncertain(rec.intent, "agent restarted mid-submit")

    async def sweep(self) -> None:
        """Approved intents whose stream message was lost."""
        now = time.time()
        for rec in await self.intents.in_status(Status.APPROVED):
            if now - rec.updated_at.timestamp() >= self.sweep_min_age_s:
                await self.execute(rec.intent.id)

    # ------------------------------------------------------------------ consuming

    async def _consume(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                entries = await self.bus.read_group(
                    EXECUTION_GROUP, self.consumer, [CONTROL, APPROVED], block_ms=1000
                )
                self._bus_ok()
                # Control (kill) messages first, whatever order they arrived in.
                entries.sort(key=lambda e: e[0] != CONTROL)
                for stream, entry_id, kind, data in entries:
                    try:
                        if stream == CONTROL:
                            # the fast path; the database says whether a flatten is still
                            # wanted (a message read late, after a release, does nothing)
                            if kind == "kill":
                                await self._kill_poll()
                        else:
                            await self.execute(uuid.UUID(str(data["intent_id"])))
                    except Exception:
                        # Left un-acked: redelivered later. Other entries still get processed.
                        self.stats["errors"] += 1
                        log.exception("entry failed", extra={"stream": stream, "id": entry_id})
                        continue
                    await self.bus.ack(stream, EXECUTION_GROUP, entry_id)
                backoff = 0.5
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("execution consume loop error; retrying")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10)

    async def _bus_ping(self) -> None:
        """The bus is reachable: asked on its own, so one slow order (the consume loop busy
        with Delta for longer than `local_deadman_s`) is not taken for a lost bus."""
        await asyncio.wait_for(self.bus.redis.ping(), timeout=BUS_PING_S)
        self._bus_ok()

    def _bus_ok(self) -> None:
        self._bus_ok_at = time.monotonic()
        if self._local_deadman_fired:
            log.warning("bus reachable again; local dead-man re-armed")
            self._local_deadman_fired = False

    # ------------------------------------------------------------------ executing

    async def execute(self, intent_id: uuid.UUID) -> Status | None:
        async with self._lock:
            rec = await self.intents.get(intent_id)
            if rec is None:
                return None
            if rec.status is Status.SUBMITTING:
                # Redelivered after a crash mid-submit: look up, never resend.
                return await self._resolve_uncertain(rec.intent, "redelivered while submitting")
            if rec.status is not Status.APPROVED:
                return rec.status
            if not await self.intents.transition(intent_id, Status.APPROVED, Status.SUBMITTING):
                cur = await self.intents.get(intent_id)
                return cur.status if cur else None
            return await self._submit(rec)

    async def _submit(self, rec: IntentRecord) -> Status:
        intent = rec.intent
        if await self._blocked_by_kill(intent):
            return await self._finish(intent, Status.FAILED, error="kill switch active")
        # Approved long ago (Execution was down or busy): the price Risk checked is gone.
        # Only what opens or adds risk expires; closes, cancels and stop moves always go.
        age = time.time() - rec.updated_at.timestamp()
        if self._new_risk(intent) and age > self.approved_max_age_s:
            self.stats["expired"] += 1
            return await self._finish(
                intent, Status.FAILED,
                error=f"expired: approved {age:.0f}s ago (limit {self.approved_max_age_s:.0f}s),"
                " not sent",
            )  # fmt: skip
        try:
            result = await self._do(intent)
        except DeltaAPIError as e:
            if e.status >= 500:
                return await self._resolve_uncertain(intent, str(e))
            # 4xx (incl. 429): the exchange refused it. Nothing was placed.
            return await self._finish(intent, Status.FAILED, error=f"{e}: {e.error}")
        except (httpx.TransportError, TimeoutError, UncertainOutcomeError) as e:
            return await self._resolve_uncertain(intent, f"{type(e).__name__}: {e}")
        except CannotSplit as e:  # checked before anything is sent: nothing was placed
            return await self._finish(intent, Status.FAILED, error=str(e))
        except Exception as e:
            log.exception("execution failed", extra={"intent_id": str(intent.id)})
            if intent.action in (Action.PLACE, Action.CLOSE_POSITION):
                return await self._resolve_uncertain(intent, f"{type(e).__name__}: {e}")
            return await self._finish(intent, Status.FAILED, error=f"{type(e).__name__}: {e}")
        return await self._finish(intent, Status.DONE, result=result)

    @staticmethod
    def _new_risk(intent: OrderIntent) -> bool:
        return intent.action is Action.PLACE and not intent.params.get("reduce_only")

    async def _blocked_by_kill(self, intent: OrderIntent) -> bool:
        """The kill switch may have been hit after Risk approved this intent."""
        if intent.action in RISK_REDUCING or intent.action is Action.SET_POSITION_BRACKET:
            return False
        if intent.action is Action.PLACE and intent.params.get("reduce_only"):
            return False
        return (await get_kill_state(self.pool)).active

    async def _do(self, intent: OrderIntent) -> dict[str, Any]:
        rest = self.rest
        symbol = intent.symbol
        product = self.products.by_symbol(symbol) if symbol else None
        a = intent.action

        if a is Action.PLACE:
            assert product is not None and intent.client_order_id
            p = PlaceParams.model_validate(intent.params)
            o = await rest.place_order(place_body(p, product, intent.client_order_id))
            await self._record(o, origin=intent.origin, intent_id=intent.id)
            return {"order": _order_summary(o)}

        if a is Action.MODIFY:
            assert product is not None
            m = ModifyParams.model_validate(intent.params)
            current = await rest.get_order(m.order_id)
            body = edit_body(m, product, int(Decimal(str(current["size"]))))
            o = await rest.edit_order(body)
            await self._record(o)
            return {"order": _order_summary(o)}

        if a is Action.CANCEL:
            assert product is not None
            c = CancelParams.model_validate(intent.params)
            cancel: dict[str, Any] = {"product_id": product.id}
            if c.order_id is not None:
                cancel["id"] = c.order_id
            else:
                cancel["client_order_id"] = c.client_order_id
            o = await rest.cancel_order(cancel)
            await self._record(o)
            return {"order": _order_summary(o)}

        if a is Action.CANCEL_ALL:
            if product is not None:
                await rest.cancel_all_orders(product.id)
                return {"cancelled_all": symbol}
            left = await self.cancel_everything()
            if left:
                raise RuntimeError(f"orders still open after cancel-all: {left}")
            return {"cancelled_all": "*"}

        if a is Action.CLOSE_POSITION:
            assert product is not None and symbol and intent.client_order_id
            cp = ClosePositionParams.model_validate(intent.params)
            size = await self._position_size(symbol)
            if size == 0:
                return {"closed": False, "reason": f"no open position in {symbol}"}
            o = await rest.place_order(
                close_body(size, product, cp.percent, intent.client_order_id)
            )
            await self._record(o, origin=intent.origin, intent_id=intent.id)
            return {"order": _order_summary(o), "position_before": size}

        if a is Action.CLOSE_ALL:
            left = await self.cancel_everything()
            return {"closed": await self._flatten(intent.id, intent.origin), "orders_left": left}

        if a is Action.SET_POSITION_BRACKET:
            assert product is not None
            b = PositionBracketParams.model_validate(intent.params)
            pb: dict[str, Any] = {
                "product_id": product.id,
                "bracket_stop_trigger_method": b.trigger_method,
            }
            if b.stop_loss_price is not None:
                pb["stop_loss_order"] = {
                    "order_type": "market_order",
                    "stop_price": format(b.stop_loss_price, "f"),
                }
            if b.take_profit_price is not None:
                pb["take_profit_order"] = {
                    "order_type": "market_order",
                    "stop_price": format(b.take_profit_price, "f"),
                }
            r = await rest.place_position_bracket(pb)
            return {"position_bracket": pb, "response": r}

        if a is Action.SET_LEVERAGE:
            assert product is not None
            lev = SetLeverageParams.model_validate(intent.params).leverage
            r = await rest.set_leverage(product.id, format(lev.normalize(), "f"))
            return {"leverage": r}

        raise ValueError(f"unsupported action {a}")

    async def _record(self, o: dict[str, Any], **kw: Any) -> None:
        """Project an exchange order into the DB. A failure here must never turn an order
        the exchange accepted into a failed or stuck intent: log it and let reconciliation
        (which re-reads every open order every few seconds) repair the row."""
        try:
            await upsert_order(self.pool, o, **kw)
        except Exception:
            self.stats["errors"] += 1
            log.exception("could not record order in DB", extra={"order_id": o.get("id")})

    async def cancel_everything(self) -> list[dict[str, Any]]:
        """Cancel every open order and VERIFY with the exchange.

        Live demo finding: DELETE /v2/orders/all with no filter answered success but left
        orders open, while the per-product form worked. So never trust the blanket call:
        re-read open orders, cancel per product, then one by one. Returns what is still
        open afterwards (empty = done)."""
        try:
            await self.rest.cancel_all_orders()
        except Exception:
            log.exception("blanket cancel-all failed; continuing per product")
        for attempt in range(3):
            left = await self.rest.get_open_orders()
            if not left:
                return []
            log.warning("orders still open after cancel", extra={"n": len(left), "try": attempt})
            for pid in sorted({int(o["product_id"]) for o in left if o.get("product_id")}):
                try:
                    await self.rest.cancel_all_orders(pid)
                except Exception:
                    log.exception("per-product cancel-all failed", extra={"product_id": pid})
            if attempt >= 1:
                for o in await self.rest.get_open_orders():
                    try:
                        await self.rest.cancel_order({"id": o["id"], "product_id": o["product_id"]})
                    except Exception:
                        log.exception("single cancel failed", extra={"order_id": o.get("id")})
        left = await self.rest.get_open_orders()
        return [{"id": o.get("id"), "symbol": o.get("product_symbol")} for o in left]

    async def _position_size(self, symbol: str) -> int:
        for p in await self.rest.get_positions():
            if (p.get("product_symbol") or p.get("symbol")) == symbol:
                return int(Decimal(str(p.get("size") or 0)))
        return 0

    async def _flatten(self, seed: uuid.UUID, origin: str) -> list[dict[str, Any]]:
        """Reduce-only market close of every open position (REST positions are authoritative).
        Each close uses a client_order_id derived from `seed` and the symbol, so a retry
        within the same run can be told apart from a new order."""
        out: list[dict[str, Any]] = []
        for p in await self.rest.get_positions():
            size = int(Decimal(str(p.get("size") or 0)))
            symbol = p.get("product_symbol") or p.get("symbol")
            if size == 0 or not symbol:
                continue
            coid = _derived_coid(seed, symbol)
            try:
                product = self.products.by_symbol(symbol)
                o = await self.rest.place_order(close_body(size, product, Decimal(100), coid))
                await self._record(o, origin=origin)
                out.append({"symbol": symbol, "size": size, "order": _order_summary(o)})
            except Exception as e:  # keep going: close what we can
                log.exception("flatten failed", extra={"symbol": symbol})
                out.append({"symbol": symbol, "size": size, "error": str(e)})
        return out

    async def _resolve_uncertain(self, intent: OrderIntent, why: str) -> Status:
        if intent.action not in (Action.PLACE, Action.CLOSE_POSITION) or not intent.client_order_id:
            # cancels/edits/leverage: state is settled by reconciliation from exchange truth
            return await self._finish(intent, Status.UNKNOWN, error=f"uncertain outcome: {why}")
        coid = intent.client_order_id
        for attempt in range(self.lookup_attempts):
            try:
                o = await self.rest.get_order_by_client_oid(coid)
            except Exception:
                log.warning("lookup by client_order_id failed", exc_info=True)
                o = None
            if o is not None:
                await self._record(o, origin=intent.origin, intent_id=intent.id)
                return await self._finish(
                    intent, Status.DONE, result={"order": _order_summary(o), "recovered": why}
                )
            await asyncio.sleep(self.lookup_delay_s * (2**attempt))
        return await self._finish(
            intent,
            Status.UNKNOWN,
            error=f"uncertain outcome ({why}); not found by client_order_id after "
            f"{self.lookup_attempts} lookups; NOT resent - reconciliation will settle it",
        )

    async def _finish(
        self,
        intent: OrderIntent,
        status: Status,
        *,
        result: Any = None,
        error: str | None = None,
    ) -> Status:
        await self.intents.transition(
            intent.id, Status.SUBMITTING, status, result=result, error=error
        )
        self.stats[status.value] = self.stats.get(status.value, 0) + 1
        await audit(
            self.pool, AGENT, f"execution.{status.value}", str(intent.id),
            details={"action": intent.action.value, "symbol": intent.symbol,
                     "result": result, "error": error},
        )  # fmt: skip
        level = logging.INFO if status is Status.DONE else logging.WARNING
        extra = {"intent_id": str(intent.id), "status": status.value, "error": error}
        log.log(level, "intent finished", extra=extra)
        try:
            await self.bus.publish_json(
                OUTCOMES, "intent",
                {"intent_id": str(intent.id), "status": status.value, "error": error},
            )  # fmt: skip
            if status is Status.UNKNOWN:
                await self._alert("execution.unknown_outcome", {"intent_id": str(intent.id),
                                                                 "error": error})  # fmt: skip
        except Exception:
            log.warning("outcome publish failed", exc_info=True)
        return status

    # ------------------------------------------------------------------ kill switch

    async def _kill_poll(self) -> None:
        """Flatten when the kill switch asks for it and it is not done yet. Read from the
        database, so it happens (and is retried until flat) even if the bus message is lost."""
        st = await get_kill_state(self.pool)
        self._flatten_wanted = st.active and st.flatten_wanted
        if self._flatten_wanted:
            await self.kill(st.reason or "kill switch", wanted_only=True)

    async def kill(self, reason: str, *, wanted_only: bool = False) -> dict[str, Any] | None:
        """Cancel everything, then flatten. Retries until flat or attempts run out.
        `wanted_only`: skip when another run finished the asked-for flatten meanwhile."""
        async with self._lock:
            if wanted_only:
                st = await get_kill_state(self.pool)
                if not (st.active and st.flatten_wanted):
                    return None
            self.stats["kills"] += 1
            run_id = uuid.uuid4()
            log.warning("KILL: cancelling all orders and flattening", extra={"reason": reason})
            report: dict[str, Any] = {"reason": reason, "rounds": []}
            for attempt in range(self.kill_flatten_attempts):
                round_: dict[str, Any] = {}
                try:
                    round_["orders_left"] = await self.cancel_everything()
                except Exception as e:
                    round_["orders_left"] = f"error: {e}"
                    log.exception("kill: cancel failed")
                try:
                    round_["closed"] = await self._flatten(
                        uuid.uuid5(run_id, str(attempt)), "system"
                    )
                except Exception as e:
                    round_["closed"] = f"error: {e}"
                    log.exception("kill: flatten failed")
                report["rounds"].append(round_)
                if round_["orders_left"] == [] and round_["closed"] == []:
                    break
                await asyncio.sleep(self.kill_settle_s)
            last = report["rounds"][-1]
            report["flat"] = last["orders_left"] == [] and last["closed"] == []
            if report["flat"]:
                await flatten_done(self.pool)
                log.warning("KILL complete: no open orders, no positions")
            else:
                log.error("KILL INCOMPLETE: check the exchange now", extra={"last_round": last})
            await audit(self.pool, AGENT, "kill.execute", "account", details=report)
            await self._alert("kill.executed", report)
            return report

    # ------------------------------------------------------------------ dead-man

    async def register_deadman(self) -> None:
        body = {
            "heartbeat_id": self.heartbeat_id,
            "impact": "contracts",
            "contract_types": self.deadman_contract_types,
            "default_ttl": self.heartbeat_ttl_ms,
            "config": [{"action": "cancel_orders", "unhealthy_count": 1}],
        }
        try:
            await self.rest.create_heartbeat(body)
            self.deadman_registered = True
            self.deadman_error = None
            await self._ack_heartbeat()
            log.info("exchange dead-man registered", extra={"ttl_ms": self.heartbeat_ttl_ms})
        except Exception as e:
            self.deadman_registered = False
            self.deadman_error = str(e)[:300]
            log.exception("exchange dead-man registration FAILED")
            await self._alert("deadman.register_failed", {"error": str(e)})

    async def _ack_heartbeat(self) -> None:
        await self.rest.ack_heartbeat(self.heartbeat_id, self.heartbeat_ttl_ms)
        self.last_heartbeat_ack = time.time()

    async def _heartbeat_loop(self) -> None:
        interval = min(HEARTBEAT_S, self.heartbeat_ttl_ms / 1000 / 3)
        while not self._stop.is_set():
            bus_age = time.monotonic() - self._bus_ok_at
            if not self.deadman_registered:
                await self.register_deadman()
            elif bus_age < self.local_deadman_s:
                # Only vouch for liveness while we can actually receive commands.
                try:
                    await self._ack_heartbeat()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self.stats["heartbeat_errors"] += 1
                    log.warning("heartbeat ack failed", exc_info=True)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
            except TimeoutError:
                pass

    async def _local_deadman_check(self) -> None:
        age = time.monotonic() - self._bus_ok_at
        if age < self.local_deadman_s or self._local_deadman_fired:
            return
        self._local_deadman_fired = True
        self.stats["local_deadman_fired"] += 1
        log.error("bus unreachable; local dead-man cancelling all orders", extra={"age_s": age})
        try:
            left = await self.cancel_everything()
        except Exception:
            log.exception("local dead-man cancel failed")
            self._local_deadman_fired = False  # try again next tick
            return
        if left:
            log.error("local dead-man: orders still open", extra={"left": left})
            self._local_deadman_fired = False
        try:
            await audit(self.pool, AGENT, "deadman.local_fired", "account",
                        details={"bus_age_s": round(age, 1)})  # fmt: skip
        except Exception:
            log.warning("could not audit local dead-man", exc_info=True)

    # ------------------------------------------------------------------ misc

    async def _alert(self, kind: str, data: dict[str, Any]) -> None:
        try:
            await self.bus.publish_json(ALERTS, kind, {"agent": AGENT, **data})
        except Exception:
            log.warning("alert publish failed", extra={"kind": kind})

    async def _refresh_products(self) -> None:
        await self.products.refresh(self.rest)

    def health(self) -> dict[str, Any]:
        return {
            "agent": AGENT,
            "ts": time.time(),
            "deadman_registered": self.deadman_registered,
            "deadman_error": self.deadman_error,
            "last_heartbeat_ack": self.last_heartbeat_ack,
            "bus_age_s": round(time.monotonic() - self._bus_ok_at, 1),
            **self.stats,
        }

    async def _health(self) -> None:
        await self.bus.heartbeat(
            AGENT, self.health(), ttl_s=max(15, int(self.health_interval_s * 3))
        )

    async def _every(self, interval_s: float, fn: Any) -> None:
        while not self._stop.is_set():
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("periodic task failed", extra={"task": fn.__name__})
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval_s)
            except TimeoutError:
                pass
