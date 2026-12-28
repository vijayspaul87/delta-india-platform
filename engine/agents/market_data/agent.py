"""Market Data agent (PLAN.md §4.1).

- Public WS: ticker, ob_l1, ob_updates (local book), trades, mark_price, candlesticks,
  funding_rate, product_updates, system_status.
- Private WS (read key): orders, positions, margins, v2/user_trades.
- After every reconnect: REST resync before trusting deltas again
    public  -> candle backfill for the outage window; order books re-snapshot via ob_updates
    private -> REST snapshot of open orders, positions and wallet balances
- Everything is normalized, published to Redis Streams and stored in Postgres/TimescaleDB.
- Outages and book desyncs are recorded in data_gaps; health is published every few seconds.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from engine.analysis.bigflow import find_walls
from engine.common.bus import RedisBus
from engine.common.clock import Clock, SystemClock
from engine.common.delta.client import DeltaClient
from engine.common.delta.errors import DeltaError
from engine.common.delta.ws import DeltaWebSocket
from engine.common.marketdata.backfill import backfill_candles, verify_and_repair
from engine.common.marketdata.candles import CandleTracker
from engine.common.marketdata.events import (
    RES_SECONDS,
    AccountSnapshot,
    BookSnapshot,
    Candle,
    Event,
    Fill,
    FundingRate,
    MarkPrice,
    ProductUpdate,
    SystemStatus,
    TickerUpdate,
    Trade,
)
from engine.common.marketdata.normalize import normalize
from engine.common.marketdata.orderbook import BookResult, OrderBook
from engine.common.marketdata.report import collapse, missing_starts
from engine.common.marketdata.store import MarketDataStore
from engine.common.products import ProductCache
from engine.common.secrets import DeltaCredentials
from engine.common.trading.streams import ALERTS

log = logging.getLogger(__name__)

AGENT = "market_data"


@dataclass
class MarketDataConfig:
    public_ws_url: str
    private_ws_url: str
    symbols: list[str]
    resolutions: list[str] = field(default_factory=lambda: ["1m"])
    mark_candles: bool = True
    book_snapshot_interval_s: float = 10.0
    book_snapshot_depth: int = 20
    # big resting orders in the full book, for the chart's "Big orders" layer (bigflow.py)
    walls_interval_s: float = 30.0
    candle_verify_interval_s: float = 60.0
    product_refresh_interval_s: float = 3600.0
    health_interval_s: float = 5.0
    backfill_on_start_hours: int = 24
    stale_after_s: float = 60.0
    book_resync_delay_s: float = 3.0
    ws_kwargs: dict[str, Any] = field(default_factory=dict)
    # self-healing: missing candles in the last `repair_lookback_hours` are fetched from REST
    # every `repair_interval_s`; a wall-clock jump (the machine slept) forces a reconnect and
    # an immediate repair; a feed down longer than `feed_alert_after_s` raises an alert.
    repair_interval_s: float = 300.0
    repair_lookback_hours: int = 24
    # the exchange corrects candles afterwards (a false spike taken out): the last
    # `recheck_hours` are compared with REST at the start and every `recheck_interval_s`
    recheck_interval_s: float = 3600.0
    recheck_hours: int = 72
    watchdog_interval_s: float = 5.0
    clock_jump_s: float = 30.0
    feed_alert_after_s: float = 120.0
    # order-flow series for research and filters: Delta's 5m FUNDING:<sym> and OI:<sym>
    # candles (funding rate, open interest), fetched from REST every `flow_interval_s`
    flow_interval_s: float = 300.0

    def public_channels(self) -> list[dict[str, Any]]:
        marks = [f"MARK:{s}" for s in self.symbols]
        chans: list[dict[str, Any]] = [
            {"name": "ticker", "symbols": self.symbols},
            {"name": "ob_l1", "symbols": self.symbols},
            {"name": "ob_updates", "symbols": self.symbols},
            {"name": "trades", "symbols": self.symbols},
            {"name": "mark_price", "symbols": marks},
            {"name": "funding_rate", "symbols": self.symbols},
            {"name": "product_updates"},
            {"name": "system_status"},
        ]
        candle_syms = self.symbols + (marks if self.mark_candles else [])
        chans += [{"name": f"candlestick_{r}", "symbols": candle_syms} for r in self.resolutions]
        return chans

    @staticmethod
    def private_channels() -> list[dict[str, Any]]:
        return [
            {"name": "orders", "symbols": ["all"]},
            {"name": "positions", "symbols": ["all"]},
            {"name": "margins"},
            {"name": "v2/user_trades", "symbols": ["all"]},
        ]


def _now_dt(clock: Clock) -> datetime:
    return datetime.fromtimestamp(clock.time(), tz=UTC)


class MarketDataAgent:
    def __init__(
        self,
        config: MarketDataConfig,
        *,
        rest: DeltaClient,
        store: MarketDataStore,
        bus: RedisBus,
        credentials: DeltaCredentials | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.cfg = config
        self.rest = rest
        self.store = store
        self.bus = bus
        self.clock = clock or SystemClock()
        self.products = ProductCache()
        self.books = {s: OrderBook(s) for s in config.symbols}
        self.candles = CandleTracker()
        self._stop = asyncio.Event()
        self._book_resync_pending: set[str] = set()
        self._book_gaps: dict[str, int] = {}
        self._feed_gaps: dict[str, tuple[int, datetime]] = {}  # feed -> (gap id, start)
        self._fill_seq: dict[str, int] = {}
        self._last_seen: dict[str, float] = {}  # symbol -> monotonic time of last ticker/trade
        self._gap_reason: dict[str, str] = {}
        self._feed_alerted: set[str] = set()
        self._repair_tried: dict[tuple[str, str, bool, int], int] = {}
        self._wd_last: tuple[float, float] | None = None  # (monotonic, wall) at last watchdog
        self.stats: dict[str, int] = {
            "book_resyncs": 0, "candle_mismatches": 0, "candles_missing": 0,
            "fill_seq_gaps": 0, "publish_errors": 0, "private_rest_errors": 0,
            "candles_repaired": 0, "candles_revised": 0, "clock_jumps": 0,
        }  # fmt: skip
        self.system_status = "unknown"

        self.public_ws = DeltaWebSocket(
            config.public_ws_url,
            name="public",
            channels=config.public_channels(),
            on_message=self._on_public,
            on_connected=self._public_connected,
            on_disconnected=self._public_disconnected,
            clock=self.clock,
            **config.ws_kwargs,
        )
        self.private_ws: DeltaWebSocket | None = None
        if credentials is not None:
            self.private_ws = DeltaWebSocket(
                config.private_ws_url,
                name="private",
                channels=config.private_channels(),
                on_message=self._on_private,
                on_connected=self._private_connected,
                on_disconnected=self._private_disconnected,
                credentials=credentials,
                clock=self.clock,
                **config.ws_kwargs,
            )

    # ================================================================ lifecycle

    async def run(self) -> None:
        now = _now_dt(self.clock)
        for feed in ("ws_public", "ws_private"):
            n = await self.store.close_open_gaps(feed, now)
            if n:
                log.warning("closed gaps left open by previous run", extra={"feed": feed, "n": n})
        await self._refresh_products()
        await self._startup_backfill()

        cfg = self.cfg
        periodic = [
            (cfg.book_snapshot_interval_s, self._snapshot_books),
            (cfg.walls_interval_s, self._record_walls),
            (cfg.candle_verify_interval_s, self._verify_candles),
            (cfg.product_refresh_interval_s, self._refresh_products),
            (cfg.health_interval_s, self._publish_health),
            (cfg.repair_interval_s, self.repair_gaps),
            (cfg.recheck_interval_s, self.recheck_candles),
            (cfg.watchdog_interval_s, self._watchdog),
            (cfg.flow_interval_s, self.refresh_flow),
        ]
        tasks = [
            asyncio.create_task(self.public_ws.run(), name="ws_public"),
            asyncio.create_task(self.store.run_flusher(self._stop), name="flusher"),
            asyncio.create_task(self._first_recheck(), name="recheck"),
            *(asyncio.create_task(self._every(i, fn)) for i, fn in periodic),
        ]
        if self.private_ws is not None:
            tasks.append(asyncio.create_task(self.private_ws.run(), name="ws_private"))
        log.info("market data agent started", extra={"symbols": self.cfg.symbols})
        await self._stop.wait()

        await self.public_ws.stop()
        if self.private_ws is not None:
            await self.private_ws.stop()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await self.store.flush()
        log.info("market data agent stopped")

    def stop(self) -> None:
        self._stop.set()

    async def _every(self, interval_s: float, fn: Any) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval_s)
                return
            except TimeoutError:
                pass
            try:
                await fn()
            except Exception:
                log.exception("periodic task failed", extra={"task": fn.__name__})

    # ================================================================ public feed

    async def _on_public(self, msg: dict[str, Any]) -> None:
        if msg.get("type") == "ob_updates":
            await self._on_book(msg)
            return
        events = normalize(msg)
        if not events:
            return
        to_publish: list[Event] = []
        for e in events:
            if isinstance(e, Trade):
                self.store.add_trade(e)
                self._last_seen[e.symbol] = self.clock.monotonic()
            elif isinstance(e, TickerUpdate):
                self._last_seen[e.symbol] = self.clock.monotonic()
            elif isinstance(e, MarkPrice):
                self.store.add_mark(e)
            elif isinstance(e, Candle):
                closed = self.candles.update(e)
                if closed is not None:
                    await self.store.upsert_candles([closed], "ws")
                    to_publish.append(closed)
            elif isinstance(e, FundingRate):
                await self.store.add_funding(e)
            elif isinstance(e, SystemStatus):
                self.system_status = e.status
                await self.store.add_system_event("system_status", e.to_dict())
                if e.status != "live":
                    log.warning("exchange system status", extra={"status": e.status})
            elif isinstance(e, ProductUpdate):
                await self.store.add_system_event("product_update", e.to_dict())
                log.warning("product update", extra=e.to_dict())
            to_publish.append(e)
        await self._publish(to_publish)

    async def _on_book(self, msg: dict[str, Any]) -> None:
        symbol = msg.get("sy") or msg.get("symbol")
        book = self.books.get(str(symbol))
        if book is None:
            return
        result = book.apply(msg)
        if result is BookResult.OK:
            if msg.get("action") == "snapshot":
                self._book_resync_pending.discard(book.symbol)
                gap = self._book_gaps.pop(book.symbol, None)
                if gap is not None:
                    await self.store.close_gap(gap, _now_dt(self.clock), backfilled=True)
            return
        if result is BookResult.RESYNC_NOT_READY or book.symbol in self._book_resync_pending:
            return  # already waiting for a fresh snapshot
        self.stats["book_resyncs"] += 1
        log.warning("order book resync", extra={"symbol": book.symbol, "reason": result.value})
        self._book_resync_pending.add(book.symbol)
        self._book_gaps[book.symbol] = await self.store.open_gap(
            f"book:{book.symbol}", _now_dt(self.clock), result.value, symbol=book.symbol
        )
        delay = self.cfg.book_resync_delay_s if result is BookResult.RESYNC_ERROR else 0.0
        asyncio.create_task(self._resubscribe_book(book.symbol, delay))  # noqa: RUF006

    async def _resubscribe_book(self, symbol: str, delay: float) -> None:
        if delay:
            await asyncio.sleep(delay)
        try:
            await self.public_ws.resubscribe("ob_updates", [symbol])
        except ConnectionError:
            pass  # reconnect will subscribe again and send a snapshot

    async def _public_connected(self) -> None:
        for book in self.books.values():
            book.reset()  # the new subscription sends a fresh snapshot
        self._book_resync_pending.clear()
        self.candles.reset()
        gap = self._feed_gaps.pop("ws_public", None)
        if gap is None:
            return
        gap_id, start = gap
        reconnected_at = _now_dt(self.clock)  # outage ends now, not after the backfill
        try:
            backfilled = await self._backfill_window(int(start.timestamp()))
        except Exception:
            # Keep the gap pending so the next reconnect tries again, then fail the resync.
            self._feed_gaps["ws_public"] = gap
            raise
        if gap_id >= 0:
            try:
                await self.store.close_gap(gap_id, reconnected_at, backfilled=backfilled)
            except Exception:
                log.exception("could not close public feed gap", extra={"gap_id": gap_id})

    async def _public_disconnected(self, reason: str) -> None:
        self._gap_reason["ws_public"] = reason
        # Each step is independent: a DB hiccup here must not stop the reconnect.
        with contextlib.suppress(Exception):
            await self.store.flush()
        if "ws_public" not in self._feed_gaps:
            start = _now_dt(self.clock)
            try:
                gap_id = await self.store.open_gap("ws_public", start, reason)
            except Exception:
                log.exception("could not record public feed gap")
                gap_id = -1  # still backfill on reconnect
            self._feed_gaps["ws_public"] = (gap_id, start)
        book_gaps, self._book_gaps = self._book_gaps, {}
        for gid in book_gaps.values():
            with contextlib.suppress(Exception):
                await self.store.close_gap(gid, _now_dt(self.clock))

    # ================================================================ private feed

    async def _on_private(self, msg: dict[str, Any]) -> None:
        events = normalize(msg)
        for e in events:
            if isinstance(e, Fill) and e.seq is not None:
                last = self._fill_seq.get(e.symbol)
                if last is not None and e.seq != last + 1:
                    self.stats["fill_seq_gaps"] += 1
                    log.error(
                        "fill sequence gap; resyncing account state",
                        extra={"symbol": e.symbol, "expected": last + 1, "got": e.seq},
                    )
                    asyncio.create_task(self._private_rest_snapshot())  # noqa: RUF006
                self._fill_seq[e.symbol] = e.seq
        await self._publish(events)

    async def _private_connected(self) -> None:
        self._fill_seq.clear()
        await self._private_rest_snapshot()
        gap = self._feed_gaps.pop("ws_private", None)
        if gap is not None and gap[0] >= 0:
            try:
                await self.store.close_gap(gap[0], _now_dt(self.clock), backfilled=True)
            except Exception:
                log.exception("could not close private feed gap", extra={"gap_id": gap[0]})

    async def _private_disconnected(self, reason: str) -> None:
        self._gap_reason["ws_private"] = reason
        if "ws_private" not in self._feed_gaps:
            start = _now_dt(self.clock)
            try:
                gap_id = await self.store.open_gap("ws_private", start, reason)
            except Exception:
                log.exception("could not record private feed gap")
                gap_id = -1
            self._feed_gaps["ws_private"] = (gap_id, start)

    async def _private_rest_snapshot(self) -> None:
        """Full account state from REST; consumers replace their state with it."""
        fetches = {
            "orders": self.rest.get_open_orders,
            "positions": self.rest.get_positions,
            "wallet": self.rest.get_wallet_balances,
        }
        snaps: list[Event] = []
        for channel, fetch in fetches.items():
            try:
                rows = await fetch()
            except DeltaError as e:
                self.stats["private_rest_errors"] += 1
                log.error(
                    "account REST snapshot failed", extra={"channel": channel, "error": str(e)}
                )
                continue
            snaps.append(AccountSnapshot(channel=channel, source="rest", symbol=None, rows=rows))
        await self._publish(snaps)

    # ================================================================ REST helpers

    async def _refresh_products(self) -> None:
        await self.products.refresh(self.rest)
        missing = [s for s in self.cfg.symbols if s not in self.products.symbols()]
        if missing:
            log.error("configured symbols not listed on exchange", extra={"missing": missing})
        await self.store.upsert_products(
            [self.products.by_symbol(s) for s in self.products.symbols()]
        )

    def _candle_series(self) -> list[tuple[str, str, bool]]:
        marks = [True, False] if self.cfg.mark_candles else [False]
        return [(s, r, m) for s in self.cfg.symbols for r in self.cfg.resolutions for m in marks]

    async def _startup_backfill(self) -> None:
        if self.cfg.backfill_on_start_hours <= 0:
            return
        now_s = int(self.clock.time())
        floor_s = now_s - self.cfg.backfill_on_start_hours * 3600
        for sym, res, is_mark in self._candle_series():
            last = await self.store.last_candle_start(sym, res, is_mark=is_mark)
            start = max(floor_s, last + 1) if last is not None else floor_s
            try:
                n = await backfill_candles(
                    self.rest, self.store, sym, res, start, now_s, is_mark=is_mark, now_s=now_s
                )
            except DeltaError as e:
                log.error(
                    "startup backfill failed", extra={"symbol": sym, "res": res, "error": str(e)}
                )
                continue
            log.info("startup backfill", extra={"symbol": sym, "res": res, "mark": is_mark, "n": n})

    async def _backfill_window(self, start_s: int) -> bool:
        now_s = int(self.clock.time())
        ok = True
        for sym, res, is_mark in self._candle_series():
            try:
                await backfill_candles(
                    self.rest, self.store, sym, res, start_s - 3600, now_s, is_mark=is_mark,
                    now_s=now_s,
                )  # fmt: skip
            except DeltaError as e:
                ok = False
                log.error("gap backfill failed", extra={"symbol": sym, "res": res, "error": str(e)})
        return ok

    async def refresh_flow(self) -> int:
        """Funding rate and open interest as 5m candles (FUNDING:BTCUSD, OI:BTCUSD), the last
        two hours each time (idempotent upserts). History: scripts/server.sh backfill-flow."""
        now_s = int(self.clock.time())
        added = 0
        for sym in self.cfg.symbols:
            for series in (f"FUNDING:{sym}", f"OI:{sym}"):
                try:
                    added += await backfill_candles(
                        self.rest, self.store, series, "5m", now_s - 7200, now_s, now_s=now_s
                    )
                except DeltaError as e:
                    log.warning("flow refresh failed", extra={"series": series, "error": str(e)})
        return added

    async def repair_gaps(self) -> int:
        """Fetch from REST every candle missing in the last repair_lookback_hours, whatever
        caused the gap (a sleep, a stalled socket, a restart). A range REST had nothing for
        is not asked again for an hour."""
        now_s = int(self.clock.time())
        start = now_s - self.cfg.repair_lookback_hours * 3600
        added = 0
        for sym, res, is_mark in self._candle_series():
            rs = RES_SECONDS[res]
            end = (now_s // rs) * rs  # the current, still-forming candle is not expected
            rows = await self.store.candles_between(sym, res, start, end, is_mark=is_mark)
            missing = missing_starts({int(r["start_s"]) for r in rows}, start, end, rs)
            for a, b in collapse(missing, rs):
                key = (sym, res, is_mark, a)
                if now_s - self._repair_tried.get(key, -(10**9)) < 3600:
                    continue
                try:
                    n = await backfill_candles(
                        self.rest, self.store, sym, res, a, b + rs, is_mark=is_mark, now_s=now_s
                    )
                except DeltaError as e:
                    log.error(
                        "candle repair failed", extra={"symbol": sym, "res": res, "error": str(e)}
                    )
                    continue
                if n == 0:
                    self._repair_tried[key] = now_s
                added += n
        if added:
            self.stats["candles_repaired"] += added
            log.warning("missing candles repaired from REST", extra={"n": added})
        return added

    async def _first_recheck(self) -> None:
        try:
            await self.recheck_candles()
        except Exception:
            log.exception("candle recheck failed")

    async def recheck_candles(self) -> int:
        """Compare the last `recheck_hours` of candles with REST and take over what the exchange
        has changed since they were stored."""
        now_s = int(self.clock.time())
        changed = 0
        for sym, res, is_mark in self._candle_series():
            try:
                r = await verify_and_repair(
                    self.rest, self.store, sym, res, is_mark=is_mark, now_s=now_s,
                    lookback=max(3, self.cfg.recheck_hours * 3600 // RES_SECONDS[res]),
                )  # fmt: skip
            except DeltaError as e:
                log.error("candle recheck failed",
                          extra={"symbol": sym, "res": res, "error": str(e)})  # fmt: skip
                continue
            n = r.revised + r.mismatched
            if n:
                log.warning("candles corrected from REST",
                            extra={"symbol": sym, "res": res, "mark": is_mark, "n": n})  # fmt: skip
            changed += n
        self.stats["candles_revised"] += changed
        return changed

    async def _watchdog(self) -> None:
        """Sleep/stall detection and feed-down alerts."""
        mono, wall = self.clock.monotonic(), self.clock.time()
        last = self._wd_last
        self._wd_last = (mono, wall)
        if last is not None and (wall - last[1]) - (mono - last[0]) > self.cfg.clock_jump_s:
            jumped = (wall - last[1]) - (mono - last[0])
            self.stats["clock_jumps"] += 1
            log.warning("clock jumped (machine slept?): reconnecting and repairing",
                        extra={"seconds": round(jumped)})  # fmt: skip
            await self.public_ws.force_reconnect()
            if self.private_ws is not None:
                await self.private_ws.force_reconnect()
            await self.repair_gaps()
        now = _now_dt(self.clock)
        for feed, (_gid, start) in list(self._feed_gaps.items()):
            down = (now - start).total_seconds()
            if down >= self.cfg.feed_alert_after_s and feed not in self._feed_alerted:
                self._feed_alerted.add(feed)
                await self._alert("feed.down", feed, {
                    "feed": feed, "down_s": round(down), "reason": self._gap_reason.get(feed, ""),
                    "severity": "critical" if feed == "ws_private" else "important",
                })  # fmt: skip
        for feed in list(self._feed_alerted):
            if feed not in self._feed_gaps:
                self._feed_alerted.discard(feed)
                await self._alert("feed.recovered", feed, {"feed": feed, "severity": "important"})

    async def _alert(self, kind: str, feed: str, data: dict[str, Any]) -> None:
        try:
            await self.bus.publish_json(ALERTS, kind, {"agent": f"market_data:{feed}", **data})
        except Exception:
            log.warning("could not publish feed alert", extra={"kind": kind, "feed": feed})

    async def _verify_candles(self) -> None:
        now_s = int(self.clock.time())
        for sym, res, is_mark in self._candle_series():
            r = await verify_and_repair(
                self.rest, self.store, sym, res, lookback=3, is_mark=is_mark, now_s=now_s
            )
            self.stats["candle_mismatches"] += r.mismatched
            self.stats["candles_missing"] += r.missing_in_db
            if r.mismatched:
                # Expected now and then: the last WS update of a candle can arrive after the
                # next candle has started. REST is authoritative and has been stored.
                log.info(
                    "ws candles differed from REST (repaired)",
                    extra={"symbol": sym, "res": res, "mark": is_mark, "n": r.mismatched},
                )

    # ================================================================ outputs

    async def _snapshot_books(self) -> None:
        for book in self.books.values():
            if not book.ready or book.seq is None or book.ts_us is None:
                continue
            snap = BookSnapshot(
                symbol=book.symbol,
                seq=book.seq,
                bids=book.bids(self.cfg.book_snapshot_depth),
                asks=book.asks(self.cfg.book_snapshot_depth),
                ts_us=int(book.ts_us),
            )
            await self.store.add_book_snapshot(snap)
            await self._publish([snap])

    async def _record_walls(self) -> None:
        for book in self.books.values():
            if not book.ready or book.ts_us is None:
                continue
            bids, asks = book.levels()
            walls = find_walls(bids, asks)
            if walls:
                await self.store.add_walls(book.symbol, _now_dt(self.clock), walls)

    async def _publish(self, events: list[Event]) -> None:
        if not events:
            return
        try:
            await self.bus.publish_many(events)
        except Exception:
            self.stats["publish_errors"] += 1
            if self.stats["publish_errors"] % 100 == 1:
                log.exception("bus publish failed")

    def health(self) -> dict[str, Any]:
        now = self.clock.monotonic()
        stale = [
            s for s in self.cfg.symbols
            if now - self._last_seen.get(s, -1e18) > self.cfg.stale_after_s
        ]  # fmt: skip
        last = self.public_ws.last_message_monotonic
        return {
            "agent": AGENT,
            "ts": time.time(),
            "public_connected": self.public_ws.connected,
            "private_connected": None if self.private_ws is None else self.private_ws.connected,
            "public_connects": self.public_ws.connect_count,
            "last_public_msg_age_s": None if last is None else round(now - last, 3),
            "books_ready": {s: b.ready for s, b in self.books.items()},
            "stale_symbols": stale,
            "system_status": self.system_status,
            "pending_rows": self.store.pending,
            "subscription_errors": {
                **self.public_ws.subscription_errors,
                **(self.private_ws.subscription_errors if self.private_ws else {}),
            },
            **self.stats,
        }

    async def _publish_health(self) -> None:
        await self.bus.heartbeat(
            AGENT, self.health(), ttl_s=max(15, int(self.cfg.health_interval_s * 3))
        )
