"""Reconciliation agent (PLAN.md §4.6). Read key only.

Live projection: consumes acct.* streams (private WS, published by the Market Data agent)
into the orders / positions / fills tables between cycles.

Every `interval_s` it compares that projection with the exchange (REST is the truth):
- orders     exchange-open orders missing from the DB are recorded (origin `external` when
             no intent placed them); DB-open orders the exchange no longer lists get their
             final state fetched.
- positions  any difference between the projection and REST is a mismatch: critical alert
             after `alert_after` consecutive cycles, kill switch after `kill_after`. The DB is
             then overwritten with the REST truth so Risk always sees reality.
- wallet     a wallet snapshot is stored (equity history for the daily-loss limit).
- intents    `unknown` intents (Execution could not tell if an order reached Delta) are
             settled by client_order_id: found -> done, absent for `unknown_grace_s` -> failed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.delta.client import DeltaClient
from engine.common.marketdata.store import us_to_dt
from engine.common.trading.audit import audit
from engine.common.trading.guard import PositionGuard
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state, set_kill_state
from engine.common.trading.models import Status
from engine.common.trading.state import (
    OPEN_STATES,
    add_fill,
    add_wallet_snapshot,
    replace_positions,
    upnl_by_settling_asset,
    upsert_order,
)
from engine.common.trading.streams import ALERTS, CONTROL
from engine.common.trading.trail import TrailManager

log = logging.getLogger(__name__)
AGENT = "reconciliation"
ACCT_STREAMS = ["acct.orders", "acct.positions", "acct.fills"]
GROUP = "recon"


def _size(v: Any) -> int:
    return int(Decimal(str(v))) if v not in (None, "") else 0


class ReconciliationAgent:
    def __init__(
        self,
        pool: asyncpg.Pool,
        bus: RedisBus,
        rest: DeltaClient,
        *,
        consumer: str = "recon-1",
        interval_s: float = 5.0,
        alert_after: int = 2,
        kill_after: int = 6,
        unknown_grace_s: float = 60.0,
        health_interval_s: float = 5.0,
    ) -> None:
        self.pool = pool
        self.bus = bus
        self.rest = rest
        self.consumer = consumer
        self.interval_s = interval_s
        self.fill_every = max(
            1, int(60 / max(interval_s, 0.1))
        )  # fill backfill about once a minute
        self.alert_after = alert_after
        self.kill_after = kill_after
        self.unknown_grace_s = unknown_grace_s
        self.health_interval_s = health_interval_s
        self.intents = IntentStore(pool)
        self.guard = PositionGuard(pool, bus)
        self.trail = TrailManager(pool, bus)
        self._stop = asyncio.Event()
        self.mismatch_streak = 0
        self.last_mismatch: dict[str, Any] | None = None
        self.last_cycle: float | None = None
        self.stats = {"cycles": 0, "external_orders": 0, "orders_closed": 0, "mismatches": 0,
                      "alerts": 0, "kills": 0, "errors": 0, "unknown_settled": 0}  # fmt: skip

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        for s in ACCT_STREAMS:
            await self.bus.ensure_group(s, GROUP)
        tasks = [
            asyncio.create_task(self._consume(), name="recon_consume"),
            asyncio.create_task(self._every(self.interval_s, self.cycle)),
            asyncio.create_task(self._every(self.health_interval_s, self._health)),
        ]
        log.info("reconciliation agent started")
        await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------ live projection

    async def _consume(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                entries = await self.bus.read_group(GROUP, self.consumer, ACCT_STREAMS)
                for stream, entry_id, kind, data in entries:
                    await self.apply_event(kind, data)
                    await self.bus.ack(stream, GROUP, entry_id)
                backoff = 0.5
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("recon consume error")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10)

    async def apply_event(self, kind: str, d: dict[str, Any]) -> None:
        if kind == "order_update" and d.get("order_id"):
            raw = dict(d.get("raw") or {})
            o = {**raw, "id": d["order_id"], "product_symbol": d["symbol"],
                 "product_id": d.get("product_id"), "client_order_id": d.get("client_order_id"),
                 "side": d.get("side") or raw.get("side", ""), "size": d.get("size"),
                 "unfilled_size": d.get("unfilled_size"), "state": d.get("state") or "open",
                 "limit_price": d.get("limit_price"),
                 "average_fill_price": d.get("average_fill_price"),
                 "updated_at": d.get("ts_us") or 0}  # fmt: skip
            origin = await self._origin_for(d.get("client_order_id"))
            await upsert_order(self.pool, o, origin=origin)
        elif kind == "position_update":
            await self.pool.execute(
                "INSERT INTO positions (symbol, product_id, size, entry_price, liquidation_price,"
                " margin, raw) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)"
                " ON CONFLICT (symbol) DO UPDATE SET size = EXCLUDED.size,"
                " entry_price = EXCLUDED.entry_price,"
                " liquidation_price = EXCLUDED.liquidation_price, margin = EXCLUDED.margin,"
                " raw = EXCLUDED.raw, updated_at = now()",
                d["symbol"], d.get("product_id"), _size(d.get("size")),
                d.get("entry_price") and Decimal(str(d["entry_price"])),
                d.get("liquidation_price") and Decimal(str(d["liquidation_price"])),
                d.get("margin") and Decimal(str(d["margin"])),
                jsonx.dumps(d.get("raw") or {}).decode(),
            )  # fmt: skip
        elif kind == "fill":
            ts = us_to_dt(int(d["ts_us"])) if d.get("ts_us") else datetime.now(UTC)
            await add_fill(self.pool, {**d, "ts": ts})

    async def _origin_for(self, coid: str | None) -> str | None:
        """Origin of the intent that placed this order, if any. None -> left as-is/external."""
        if not coid:
            return None
        rec = await self.intents.by_client_order_id(coid)
        return rec.intent.origin if rec else None

    # ------------------------------------------------------------ reconciliation cycle

    async def cycle(self) -> dict[str, Any]:
        report: dict[str, Any] = {}
        report["orders"] = await self._reconcile_orders()
        exch_positions = await self.rest.get_positions()
        report["positions"] = await self._reconcile_positions(exch_positions)
        balances = await self.rest.get_wallet_balances()
        await add_wallet_snapshot(self.pool, balances, upnl_by_settling_asset(exch_positions))
        report["unknown_settled"] = await self._settle_unknown_intents()
        try:
            report["guard"] = await self.guard.check()
        except Exception:
            self.stats["errors"] += 1
            log.exception("position guard failed")
        try:
            report["trail"] = await self.trail.check()  # global trailing switch (Risk page)
        except Exception:
            self.stats["errors"] += 1
            log.exception("trailing stop failed")
        if self.stats["cycles"] % self.fill_every == 0:
            try:
                report["fills_backfilled"] = await self.backfill_fills()
            except Exception:
                log.warning("fill backfill failed; retrying next time", exc_info=True)
        self.stats["cycles"] += 1
        self.last_cycle = time.time()
        return report

    async def backfill_fills(self) -> int:
        """Fills come live from the private WebSocket (v2/user_trades); any missed while it was
        down (key or network trouble, restarts) are fetched from GET /v2/fills. First run:
        the last 30 days; then from the newest stored fill minus 10 minutes. A REST fill that
        matches one already stored (same order, side, size, price, within 2 s) is skipped, so
        the WebSocket and REST copies of one fill are never counted twice."""
        newest = await self.pool.fetchval("SELECT max(ts) FROM fills")
        since = (
            (newest - timedelta(minutes=10)) if newest else datetime.now(UTC) - timedelta(days=30)
        )
        rows = await self.rest.get_fills(int(since.timestamp() * 1_000_000))
        added = 0
        for r in rows:
            f = _rest_fill(r)
            if f is None:
                continue
            dup = await self.pool.fetchval(
                "SELECT 1 FROM fills WHERE fill_id = $1 OR (order_id = $2 AND side = $3"
                " AND size = $4 AND price = $5 AND abs(extract(epoch FROM ts - $6)) <= 2)",
                f["fill_id"], f["order_id"], f["side"], f["size"], f["price"], f["ts"],
            )  # fmt: skip
            if dup:
                continue
            await add_fill(self.pool, f)
            added += 1
        if added:
            log.info("backfilled fills from REST", extra={"added": added})
        return added

    async def _reconcile_orders(self) -> dict[str, int]:
        exch = await self.rest.get_open_orders()
        exch_ids = {int(o["id"]) for o in exch}
        known = {
            r["id"]: r["origin"]
            for r in await self.pool.fetch(
                "SELECT id, origin FROM orders WHERE id = ANY($1::bigint[])", list(exch_ids)
            )
        }
        new_external = 0
        for o in exch:
            origin = await self._origin_for(o.get("client_order_id"))
            if int(o["id"]) not in known and origin is None:
                new_external += 1
                await audit(self.pool, AGENT, "order.external_detected", str(o["id"]),
                            details={"symbol": o.get("product_symbol"), "side": o.get("side"),
                                     "size": o.get("size")})  # fmt: skip
            await upsert_order(self.pool, o, origin=origin)
        # DB says open, exchange disagrees: fetch the final state
        stale = await self.pool.fetch(
            "SELECT id FROM orders WHERE state = ANY($1::text[]) AND NOT (id = ANY($2::bigint[]))",
            list(OPEN_STATES),
            list(exch_ids),
        )
        closed = 0
        for r in stale[:50]:
            try:
                o = await self.rest.get_order(int(r["id"]))
                await upsert_order(self.pool, o)
                if o.get("state") in OPEN_STATES:  # raced: it is open after all
                    continue
            except Exception:
                log.warning("final-state lookup failed", extra={"order_id": r["id"]})
                await self.pool.execute(
                    "UPDATE orders SET state = 'closed', updated_at = now() WHERE id = $1",
                    r["id"],
                )
            closed += 1
        self.stats["external_orders"] += new_external
        self.stats["orders_closed"] += closed
        return {"open": len(exch), "external_new": new_external, "closed": closed}

    async def _reconcile_positions(self, exch_rows: list[dict[str, Any]]) -> dict[str, Any]:
        exch: dict[str, int] = {}
        for p in exch_rows:
            sym = p.get("product_symbol") or p.get("symbol")
            if sym and _size(p.get("size")):
                exch[str(sym)] = _size(p.get("size"))
        db = {
            r["symbol"]: int(r["size"])
            for r in await self.pool.fetch("SELECT symbol, size FROM positions")
            if int(r["size"]) != 0
        }
        diff = {
            s: {"db": db.get(s, 0), "exchange": exch.get(s, 0)}
            for s in set(db) | set(exch)
            if db.get(s, 0) != exch.get(s, 0)
        }
        await replace_positions(self.pool, exch_rows)  # Risk must always see the truth
        if not diff:
            if self.mismatch_streak:
                log.info("positions back in sync", extra={"after_cycles": self.mismatch_streak})
            self.mismatch_streak = 0
            self.last_mismatch = None
            return {"in_sync": True}

        self.mismatch_streak += 1
        self.stats["mismatches"] += 1
        self.last_mismatch = diff
        log.warning("position mismatch", extra={"diff": diff, "streak": self.mismatch_streak})
        if self.mismatch_streak == self.alert_after:
            self.stats["alerts"] += 1
            await audit(self.pool, AGENT, "recon.mismatch", "positions", details=diff)
            await self.bus.publish_json(
                ALERTS, "recon.mismatch",
                {"agent": AGENT, "severity": "critical", "diff": diff,
                 "streak": self.mismatch_streak},
            )  # fmt: skip
        if self.mismatch_streak >= self.kill_after and not (await get_kill_state(self.pool)).active:
            self.stats["kills"] += 1
            reason = f"persistent position mismatch ({self.mismatch_streak} cycles): {diff}"
            await set_kill_state(self.pool, True, actor=AGENT, reason=reason[:500], flatten=True)
            await self.bus.publish_json(CONTROL, "kill", {"reason": reason[:500], "by": AGENT})
            await self.bus.publish_json(
                ALERTS, "kill.auto", {"agent": AGENT, "severity": "critical", "reason": reason}
            )
        return {"in_sync": False, "diff": diff, "streak": self.mismatch_streak}

    async def _settle_one(self, rec: Any, now: datetime) -> int:
        coid = rec.intent.client_order_id
        if not coid:
            return 0
        o = await self.rest.get_order_by_client_oid(coid)
        if o is not None:
            await upsert_order(self.pool, o, origin=rec.intent.origin, intent_id=rec.intent.id)
            ok = await self.intents.transition(
                rec.intent.id, Status.UNKNOWN, Status.DONE,
                result={"order": {k: o.get(k) for k in ("id", "state", "size")},
                        "settled_by": AGENT},
            )  # fmt: skip
        elif (now - rec.updated_at).total_seconds() >= self.unknown_grace_s:
            ok = await self.intents.transition(
                rec.intent.id, Status.UNKNOWN, Status.FAILED,
                error=f"not on exchange {self.unknown_grace_s:.0f}s later: never placed",
            )  # fmt: skip
        else:
            return 0
        if ok:
            await audit(self.pool, AGENT, "intent.settled", str(rec.intent.id),
                        details={"found": o is not None})  # fmt: skip
        return 1 if ok else 0

    async def _settle_unknown_intents(self) -> int:
        settled = 0
        now = datetime.now(UTC)
        for rec in await self.intents.in_status(Status.UNKNOWN):
            try:
                settled += await self._settle_one(rec, now)
            except Exception:  # one bad lookup must not stop the guard and trailing
                log.exception("settle failed", extra={"intent": str(rec.intent.id)})
        self.stats["unknown_settled"] += settled
        return settled

    # ------------------------------------------------------------ misc

    def health(self) -> dict[str, Any]:
        return {"agent": AGENT, "ts": time.time(), "last_cycle": self.last_cycle,
                "mismatch_streak": self.mismatch_streak, "last_mismatch": self.last_mismatch,
                **self.stats, **{f"guard_{k}": v for k, v in self.guard.stats.items()}}  # fmt: skip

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


def _rest_fill(r: dict[str, Any]) -> dict[str, Any] | None:
    """A GET /v2/fills row in the shape add_fill() stores."""
    try:
        raw_ts = r.get("created_at")
        if isinstance(raw_ts, int | float) or (isinstance(raw_ts, str) and raw_ts.isdigit()):
            ts = us_to_dt(int(raw_ts))
        else:
            ts = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
        pos = ((r.get("meta_data") or {}).get("new_position") or {}).get("size")
        reason = r.get("fill_type")
        return {
            "fill_id": str(r["id"]),
            "order_id": int(r["order_id"]) if r.get("order_id") else None,
            "client_order_id": r.get("client_order_id"),
            "symbol": r.get("product_symbol") or (r.get("product") or {}).get("symbol"),
            "side": r["side"],
            "size": Decimal(str(r["size"])),
            "price": Decimal(str(r["price"])),
            "role": r.get("role"),
            "reason": None if reason in (None, "normal") else reason,
            "position_after": pos,
            "ts": ts,
        }
    except (KeyError, TypeError, ValueError, ArithmeticError):
        log.warning("unreadable fill from REST", extra={"id": r.get("id")})
        return None
