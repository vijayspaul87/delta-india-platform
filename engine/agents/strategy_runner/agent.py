"""Strategy runner (PLAN.md §4.2): trades the registered strategies from the app.

Holds no Delta keys. For each strategy that is in a trading state (paper / live_small / live)
and not paused, it watches the stored 1m candles; when a bar of the strategy's entry
timeframe closes it runs the same `evaluate()` the backtester uses and acts on that bar's
signal. Every order is an intent (origin `strategy:<name>`) that goes Risk -> Execution, so
limits and the kill switch apply as for any other order.

On a live server (DELTA_ENV=production) the "paper" state never sends orders, but it runs the
very same steps as a live trade below (entry, fill, stop, trailing, break-even, trend-flip /
target / time exits, all on the same closed bars); only the exchange is simulated on 1m
candles: a limit fills when a candle reaches it, the stop triggers when a candle crosses it,
exits fill at the bar close like a market order. The trade is recorded in the bot ledger
(bot_trades, runner_managed). So paper results show what live would do. "live_small" / "live"
trade for real. On testnet, "paper" trades testnet as before.

Life of a trade (one position per strategy, one strategy per symbol):
  flat    -> signal: entry order (limit at the signal price, or market), size from equity x
             risk %, stop distance and contract value, capped by max contracts
  entry   -> filled: a reduce-only stop-market order on the exchange (triggered by mark
             price) protects the position even if this agent stops; unfilled after
             `limit_bars` bars: cancelled
  open    -> each closed bar: trailing stop / break-even move the exchange stop (modify);
             a fixed target, the trend turning or the time limit close the position
  open    -> the position is gone (stop hit, kill switch, manual close): back to flat
State is saved after every step (table strategy_state), so a restart picks up where it was;
each step is written to strategy_events for the Strategies page.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from engine.agents.setups.bot import Bot, far_target, open_paper_trade
from engine.backtest.run import warmup_minutes
from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.products import ProductCache
from engine.common.trading.closes import retry_failed_close
from engine.common.trading.entryguard import entry_block
from engine.common.trading.intents import IntentStore
from engine.common.trading.killswitch import get_kill_state
from engine.common.trading.limits import LimitStore, live_environment
from engine.common.trading.models import Action, OrderIntent, Status
from engine.common.trading.state import equity
from engine.common.trading.streams import ALERTS, submit_intent
from engine.strategies.data import load_1m
from engine.strategies.mtf import MtfParams, evaluate
from engine.strategies.registry import SCHEMAS, strategy_name
from engine.strategies.ta import Bar, bucket_start, resample

log = logging.getLogger(__name__)
AGENT = "strategy_runner"
RUNNERS = frozenset(SCHEMAS)  # strategies this agent knows how to trade
TRADING_STATES = ("paper", "live_small", "live")
OPEN_ORDER_STATES = ("open", "pending")


MAX_RISK_PCT = 1.0  # a strategy's risk per trade, whatever its settings say


@dataclass
class RunState:
    phase: str = "flat"  # flat | entry | open | closing
    side: int = 0
    size: int = 0
    symbol: str = ""
    entry_intent: str | None = None
    entry_order_id: int | None = None
    entry_deadline: float = 0.0
    entry_price: float = 0.0
    stop: float = 0.0
    r_dist: float = 0.0
    best: float = 0.0
    be_done: bool = False
    stop_intent: str | None = None
    stop_order_id: int | None = None
    opened_bar: int = 0
    last_bar: int = 0  # start of the last closed entry-timeframe bar evaluated
    paper: bool = False  # simulated trade (Paper on a live server)
    paper_trade_id: int | None = None  # its bot_trades row
    paper_seen: int = 0  # simulated exchange: 1m candles before this time are processed
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, raw: Any) -> RunState:
        d = jsonx.loads(raw) if isinstance(raw, str | bytes) else dict(raw or {})
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def effective_params(name: str, saved: dict[str, Any] | None) -> MtfParams:
    _, defaults = SCHEMAS[name]
    return MtfParams.from_params({**defaults, **(saved or {})})


def closed_bar_start(last_1m_start: int, minutes: int) -> int | None:
    """Start of the newest entry-timeframe bar that has fully closed, given the start of the
    newest stored 1m candle (which is itself still forming)."""
    current = bucket_start(last_1m_start, minutes)
    prev = bucket_start(current - 60, minutes)  # the bar before the current one
    return prev if prev < current else None


class StrategyRunner:
    def __init__(
        self,
        pool: asyncpg.Pool,
        bus: RedisBus,
        *,
        products: ProductCache | None = None,
        interval_s: float = 15.0,
        health_interval_s: float = 5.0,
        clock: Any = time.time,
        symbols: list[str] | None = None,
        paper_contracts: int = 0,
    ) -> None:
        self.symbols = symbols or []  # symbols strategies may open trades on (empty = any)
        self.paper_contracts = paper_contracts  # simulated paper trades: fixed size (0 = by risk)
        # On a live server "paper" means simulated (no orders); on testnet it trades testnet.
        self.paper_is_simulated = live_environment()
        self.pool = pool
        self.bus = bus
        self.products = products or ProductCache()
        self.interval_s = interval_s
        self.health_interval_s = health_interval_s
        self.clock = clock
        self.intents = IntentStore(pool)
        self.stats: dict[str, Any] = {"cycles": 0, "signals": 0, "orders": 0, "errors": 0}
        self._stop = asyncio.Event()
        self._products_loaded = products is not None

    def stop(self) -> None:
        self._stop.set()

    def health(self) -> dict[str, Any]:
        return {"agent": AGENT, "ts": time.time(), "ok": True, **self.stats}

    async def run(self) -> None:
        tasks = [
            asyncio.create_task(self._every(self.interval_s, self.cycle)),
            asyncio.create_task(self._every(self.health_interval_s, self._health)),
        ]
        log.info("strategy runner started")
        await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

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

    # ------------------------------------------------------------------ main loop

    async def cycle(self) -> None:
        self.stats["cycles"] += 1
        if not self._products_loaded:
            rows = await self.pool.fetch("SELECT raw FROM products")
            self.products.load(
                [jsonx.loads(r["raw"]) if isinstance(r["raw"], str) else r["raw"] for r in rows]
            )
        rows = await self.pool.fetch(
            "SELECT s.name, s.state, s.paused, s.params, s.paper_params, t.state AS run"
            " FROM strategies s LEFT JOIN strategy_state t ON t.name = s.name"
        )
        for r in rows:
            if r["name"] not in RUNNERS:
                continue
            active = r["state"] in TRADING_STATES and not r["paused"]
            st = RunState.load(r["run"]) if r["run"] else RunState()
            if not active and st.phase == "flat":
                continue  # nothing to trade and nothing to look after
            try:
                # paper trades use the paper settings; live ones the live settings (migration 0067)
                params = r["params"]
                if r["state"] == "paper" and r["paper_params"] not in (None, "{}", {}):
                    params = r["paper_params"]
                saved = jsonx.loads(params) if isinstance(params, str | bytes) else params
                p = effective_params(r["name"], saved)
                if self.symbols and p.symbol not in self.symbols:
                    # not a traded symbol (TRADE_SYMBOLS): no new trades, still manage one open
                    active = False
                    if st.phase == "flat":
                        continue
                await self.step(r["name"], p, st, active)
            except Exception as e:
                self.stats["errors"] += 1
                log.exception("strategy step failed", extra={"strategy": r["name"]})
                await self.event(r["name"], "error", {"error": str(e)[:300]})

    async def step(self, name: str, p: MtfParams, st: RunState, active: bool) -> None:
        """One pass for one strategy: follow up its orders, then act on a newly closed bar.
        A paused strategy still looks after a position it already holds (stop, exits)."""
        if st.phase == "flat":
            st.symbol = p.symbol
        symbol = st.symbol or p.symbol
        pos = await self.position(symbol)
        if st.paper:
            await self.paper_follow_up(name, p, st)
        else:
            await self.follow_up(name, p, st, pos)

        last = await self.pool.fetchval(
            "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'", symbol
        )
        if last is not None:
            bar = closed_bar_start(int(last.timestamp()), p.ltf_minutes)
            if bar is not None and bar > st.last_bar:
                await self.on_bar(name, p, st, pos, bar, active)
                st.last_bar = bar
        await self.save(name, st)

    # ------------------------------------------------------------------ follow-up

    async def follow_up(self, name: str, p: MtfParams, st: RunState, pos: int) -> None:
        if st.phase == "entry":
            rec = await self.intents.get(uuid.UUID(st.entry_intent)) if st.entry_intent else None
            if rec is None:
                return
            if rec.status in (Status.REJECTED, Status.FAILED):
                await self.event(
                    name, "skip", {"why": "entry refused", "reason": rec.reject_reason or rec.error}
                )
                self.reset(st)
                return
            if rec.status is Status.DONE and st.entry_order_id is None:
                st.entry_order_id = _order_id(rec.result)
            filled = pos * st.side > 0
            order_open = await self.order_open(st.entry_order_id)
            expired = self.clock() >= st.entry_deadline
            if filled and (not order_open or abs(pos) >= st.size or expired):
                if order_open and st.entry_order_id:  # partly filled: drop the rest
                    await self.submit(
                        name,
                        Action.CANCEL,
                        st.symbol,
                        f"{name}:{st.entry_intent}:cancel-rest",
                        order_id=st.entry_order_id,
                    )
                st.size = abs(pos)
                st.phase = "open"
                await self.event(
                    name, "filled", {"size": st.size, "side": st.side, "stop": st.stop}
                )
                await self.place_stop(name, st)
                await self.ledger_open(name, st)
            elif not filled and expired and rec.status is Status.DONE:
                if order_open and st.entry_order_id:
                    await self.submit(
                        name,
                        Action.CANCEL,
                        st.symbol,
                        f"{name}:{st.entry_intent}:cancel",
                        order_id=st.entry_order_id,
                    )
                await self.event(
                    name, "skip", {"why": f"entry not filled within {p.limit_bars} bars"}
                )
                self.reset(st)
        elif st.phase in ("open", "closing"):
            if pos * st.side <= 0:  # the position is gone: stop hit, kill switch or manual close
                await self.ledger_close(st)
                if st.stop_order_id and await self.order_open(st.stop_order_id):
                    await self.submit(
                        name,
                        Action.CANCEL,
                        st.symbol,
                        f"{name}:{st.stop_intent}:cancel",
                        order_id=st.stop_order_id,
                    )
                await self.event(name, "exit", {"why": "position closed", "phase": st.phase})
                self.reset(st)
                return
            st.size = abs(pos)
            if st.phase == "closing" and st.extra.get("close_key"):
                # asked to close, still open: a refused close is sent again
                did = await retry_failed_close(
                    self.pool, self.bus, origin=f"strategy:{name}", actor=f"strategy:{name}",
                    symbol=st.symbol, key=st.extra["close_key"], who=f"strategy:{name}",
                    percent=Decimal(100),
                )  # fmt: skip
                if did == "retried":
                    await self.event(name, "retry", {"why": "close refused, sent again"})
            if st.stop_intent and st.stop_order_id is None:
                rec = await self.intents.get(uuid.UUID(st.stop_intent))
                if rec is not None and rec.status is Status.DONE:
                    st.stop_order_id = _order_id(rec.result)
                elif rec is not None and rec.status in (Status.REJECTED, Status.FAILED):
                    # never hold a position without its stop: close it instead
                    await self.event(
                        name,
                        "error",
                        {
                            "why": "protective stop refused; closing the position",
                            "reason": rec.reject_reason or rec.error,
                        },
                    )
                    st.extra["close_key"] = f"strategy:{name}:{st.entry_intent}:close-nostop"
                    await self.submit(
                        name,
                        Action.CLOSE_POSITION,
                        st.symbol,
                        st.extra["close_key"],
                        percent=Decimal(100),
                    )
                    st.phase = "closing"
                    return
            if st.stop_order_id and not await self.order_open(st.stop_order_id):
                st.stop_order_id = st.stop_intent = None  # cancelled (e.g. kill switch): re-place
            if st.stop_intent is None and st.phase == "open":
                await self.place_stop(name, st)

    async def place_stop(self, name: str, st: RunState) -> None:
        side = "sell" if st.side == 1 else "buy"
        key = f"strategy:{name}:{st.entry_intent}:stop:{int(self.clock())}"
        rec = await self.submit(
            name,
            Action.PLACE,
            st.symbol,
            key,
            side=side,
            size=st.size,
            kind="stop_market",
            stop_price=Decimal(str(st.stop)),
            reduce_only=True,
            stop_trigger_method="mark_price",
        )
        st.stop_intent = str(rec.intent.id) if rec else None
        st.stop_order_id = None

    # ------------------------------------------------------------------ on a closed bar

    async def on_bar(
        self, name: str, p: MtfParams, st: RunState, pos: int, bar: int, active: bool
    ) -> None:
        span = p.ltf_minutes * 60
        warm = max(warmup_minutes(p), p.htf_minutes * p.htf_ema_slow) * 60
        since = datetime.fromtimestamp(bar - int(warm * 1.3) - 86400, UTC)
        mark = await self.has_mark(st.symbol or p.symbol)
        one_min = await load_1m(self.pool, st.symbol or p.symbol, since, mark=mark)
        one_min = [b for b in one_min if b.time < bar + span]  # only the closed bars
        if not one_min:
            return
        ltf = [b for b in resample(one_min, p.ltf_minutes) if b.time <= bar]
        htf = resample(one_min, p.htf_minutes)
        if not ltf or ltf[-1].time != bar:
            return
        need = warmup_minutes(p) * 60
        have = one_min[-1].time - one_min[0].time
        if have < need and st.phase == "flat":
            # indicators not warmed up: signals would not match the backtests, so no entries
            if st.extra.get("short_history") != bar // 86400:
                st.extra["short_history"] = bar // 86400  # say so once a day, not every bar
                await self.event(
                    name,
                    "skip",
                    {
                        "why": f"only {have // 86400} days of 1m history, needs {need // 86400}:"
                        " backfill candles first (docs/strategies/mtf_trend.md)",
                    },
                )
            return
        zone = resample(one_min, p.zone_minutes) if p.zone_minutes else None
        ev = evaluate(ltf, htf, p, zone)
        i = len(ltf) - 1
        b = ltf[i]
        trend = ev.htf_trend[i]
        atr = ev.atr[i]

        if st.phase == "open":
            await self.manage(name, p, st, b, trend, atr, i)
            return
        sig = ev.signals[i]
        if sig is None or not active or st.phase != "flat":
            return
        self.stats["signals"] += 1
        if (await get_kill_state(self.pool)).active:
            await self.event(name, "skip", {"why": "kill switch is on", "setup": sig.setup})
            return
        lim = await LimitStore(self.pool).load(p.symbol)
        mode = "paper" if await self.state_of(name) == "paper" else "live"
        side = "buy" if sig.side > 0 else "sell"
        # no fixed target (rr 0): the signal's target is the entry, so 2R scores a blocked one
        goal = sig.target if p.rr > 0 else sig.price + 2 * (sig.price - sig.stop)
        plan = (float(b.close), float(sig.stop), float(goal))
        blocked = await entry_block(
            self.pool, lim, name, mode, datetime.now(UTC), p.symbol, side, plan
        )
        if blocked:
            await self.event(name, "skip", {"why": blocked, "setup": sig.setup})
            day = datetime.now(UTC).strftime("%Y-%m-%d")
            if blocked.startswith("circuit breaker") and st.extra.get("breaker_day") != day:
                st.extra["breaker_day"] = day  # say it once a day
                await self.bus.publish_json(ALERTS, "strategy.paused", {
                    "severity": "important", "agent": f"breaker:{name}",
                    "title": f"{strategy_name(name)} ({mode}) paused until tomorrow:"
                             f" {blocked}"})  # fmt: skip
            return
        simulated = self.paper_is_simulated and mode == "paper"
        if pos != 0 and not simulated:  # paper on a live server ignores real positions
            await self.event(
                name,
                "skip",
                {
                    "why": f"{st.symbol or p.symbol} already has a position ({pos})",
                    "setup": sig.setup,
                },
            )
            return
        if not simulated:
            other = await self.pool.fetchval(
                "SELECT name FROM strategy_state WHERE name <> $1 AND state->>'symbol' = $2"
                " AND state->>'phase' IN ('entry', 'open', 'closing')"
                " AND NOT coalesce((state->>'paper')::boolean, false) LIMIT 1",
                name,
                p.symbol,
            )
            if other:  # Delta keeps one net position per symbol: never share it
                await self.event(name, "skip", {
                    "why": f"{other} already has an order or position on {p.symbol}",
                    "setup": sig.setup})  # fmt: skip
                return
        size, why = await self.size_for(p, sig.price, sig.stop)
        if size < 1:
            await self.event(name, "skip", {"why": why, "setup": sig.setup})
            return
        st.symbol = p.symbol
        st.side, st.size, st.stop = sig.side, size, sig.stop
        st.entry_price = sig.price
        st.r_dist = abs(sig.price - sig.stop)
        st.best = sig.price
        st.be_done = False
        st.opened_bar = bar
        st.entry_deadline = self.clock() + p.limit_bars * span
        side = "buy" if sig.side == 1 else "sell"
        if self.paper_is_simulated and await self.state_of(name) == "paper":
            await self.paper_entry(name, p, st, sig, bar, size, span)
            return
        key = f"strategy:{name}:{bar}:entry"
        params: dict[str, Any] = {"side": side, "size": size}
        if p.entry_mode == "limit":
            params |= {"kind": "limit", "limit_price": Decimal(str(sig.price))}
        else:
            params |= {"kind": "market"}
        rec = await self.submit(name, Action.PLACE, st.symbol, key, **params)
        if rec is None:
            self.reset(st)
            return
        st.entry_intent = str(rec.intent.id)
        st.phase = "entry"
        await self.event(
            name,
            "entry",
            {
                "setup": sig.setup,
                "side": side,
                "size": size,
                "price": sig.price,
                "stop": sig.stop,
                "mode": p.entry_mode,
            },
        )

    async def manage(
        self, name: str, p: MtfParams, st: RunState, b: Bar, trend: int, atr: float, i: int
    ) -> None:
        side = st.side
        st.best = max(st.best, b.high) if side == 1 else min(st.best, b.low)
        gain = (st.best - st.entry_price) * side
        new_stop = st.stop
        if p.breakeven_r > 0 and not st.be_done and gain >= p.breakeven_r * st.r_dist:
            new_stop = max(new_stop, st.entry_price) if side == 1 else min(new_stop, st.entry_price)
            st.be_done = True
        trail_on = (await LimitStore(self.pool).load(st.symbol)).trailing_stop  # global switch
        if trail_on and p.trail_atr > 0 and gain >= p.trail_after_r * st.r_dist and atr == atr:
            trail = st.best - side * p.trail_atr * atr
            new_stop = max(new_stop, trail) if side == 1 else min(new_stop, trail)
        exit_why = None
        if p.exit_on_htf_flip and trend == -side:
            exit_why = "trend turned"
        elif (
            p.rr > 0
            and (b.high if side == 1 else b.low) * side
            >= (st.entry_price + side * p.rr * st.r_dist) * side
        ):
            exit_why = f"target {p.rr}R"
        elif (b.time - st.opened_bar) // (p.ltf_minutes * 60) >= p.max_hold_bars:
            exit_why = "time limit"
        if exit_why and st.paper:
            # simulated market close at this bar's close (live sends it right after the bar)
            await self.paper_close(name, st, Decimal(str(b.close)),
                                   "tp" if exit_why.startswith("target") else "closed",
                                   exit_why, market=True)  # fmt: skip
            return
        if exit_why:
            st.extra["exit_why"] = exit_why
            st.extra["close_key"] = f"strategy:{name}:{st.entry_intent}:close:{b.time}"
            await self.submit(
                name,
                Action.CLOSE_POSITION,
                st.symbol,
                st.extra["close_key"],
                percent=Decimal(100),
            )
            st.phase = "closing"
            await self.event(name, "exit", {"why": exit_why, "price": b.close})
            return
        if new_stop != st.stop and st.paper:
            await self.pool.execute(
                "UPDATE bot_trades SET stop_loss = $2 WHERE id = $1",
                st.paper_trade_id,
                Decimal(str(round(new_stop, 8))),
            )
            await self.event(name, "trail", {"from": st.stop, "to": new_stop, "paper": True})
            st.stop = new_stop
            return
        if new_stop != st.stop and st.stop_order_id:
            await self.submit(
                name,
                Action.MODIFY,
                st.symbol,
                f"strategy:{name}:{st.entry_intent}:trail:{b.time}",
                order_id=st.stop_order_id,
                stop_price=Decimal(str(round(new_stop, 8))),
            )
            await self.event(name, "trail", {"from": st.stop, "to": new_stop})
            st.stop = new_stop

    # ------------------------------------------------------------------ ledger (live)

    async def ledger_open(self, name: str, st: RunState) -> None:
        """A live strategy trade goes into the bot ledger too (Bot -> Analysis, the reports,
        the circuit breaker), like paper ones: entry at the real average fill price."""
        try:
            avg = await self.pool.fetchval(
                "SELECT average_fill_price FROM orders WHERE id = $1", st.entry_order_id
            )
            entry = Decimal(str(avg)) if avg else Decimal(str(st.entry_price))
            stop0 = st.entry_price - st.side * st.r_dist
            mode = "paper" if await self.state_of(name) == "paper" else "live"
            t = await open_paper_trade(
                self.pool, self.bus, name, st.symbol, "buy" if st.side == 1 else "sell",
                st.size, entry, Decimal(str(stop0)),
                far_target("buy" if st.side == 1 else "sell", entry),
                f"{name}:{st.entry_intent}", runner_managed=True, mode=mode,
            )  # fmt: skip
            st.extra["ledger_id"] = int(t["id"]) if t else None
        except Exception:
            log.exception("ledger open failed", extra={"strategy": name})

    async def ledger_close(self, st: RunState) -> None:
        tid = st.extra.get("ledger_id")
        if not tid:
            return
        try:
            t = await self.pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", tid)
            if t is None or t["closed_at"] is not None:
                return
            px = await self.pool.fetchval(
                "SELECT price FROM fills WHERE symbol = $1 AND side = $2 AND ts > $3"
                " ORDER BY ts DESC LIMIT 1",
                st.symbol,
                "sell" if st.side == 1 else "buy",
                t["filled_at"] or t["opened_at"],
            )
            why = st.extra.get("exit_why") or ""
            stop0 = st.entry_price - st.side * st.r_dist
            if why.startswith("target"):
                result = "tp"
            elif why:
                result = "closed"
            else:  # the exchange stop
                result = "trail" if (st.stop - stop0) * st.side > 1e-9 else "sl"
            await Bot(self.pool, self.bus).close_trade(
                t, result, Decimal(str(px)) if px is not None else None,
                why or "stop / closed on the exchange", market=True,
            )  # fmt: skip
        except Exception:
            log.exception("ledger close failed")

    # ------------------------------------------------------------------ paper (simulated)

    async def paper_entry(
        self, name: str, p: MtfParams, st: RunState, sig: Any, bar: int, size: int, span: int
    ) -> None:
        """Paper on a live server: the same entry as live, against a simulated exchange."""
        if self.paper_contracts > 0:  # by risk like live; PAPER_CONTRACTS only caps it
            size = min(size, self.paper_contracts)
        st.size = size
        limit = p.entry_mode == "limit"
        side = "buy" if sig.side == 1 else "sell"
        # the strategy's own target, if it has one; else none (exits are the trail etc.). With
        # rr 0 the signal's target IS the entry: never store that as the trade's target
        price = Decimal(str(sig.price))
        target = float(sig.target) if p.rr > 0 else float(far_target(side, price))
        t = await open_paper_trade(
            self.pool, self.bus, name, p.symbol, side, size, Decimal(str(sig.price)),
            Decimal(str(sig.stop)), Decimal(str(round(target, 8))), f"{name}:{bar}",
            entry_kind="limit" if limit else "market", filled=not limit,
            expires_at=datetime.fromtimestamp(st.entry_deadline, UTC) if limit else None,
            runner_managed=True,
        )  # fmt: skip
        if t is None:
            why = "an open paper trade already exists, or the stop is on the wrong side"
            await self.event(name, "skip", {"why": why})
            self.reset(st)
            return
        st.paper, st.paper_trade_id = True, int(t["id"])
        st.paper_seen = bar + span  # candles after the signal bar
        st.phase = "entry" if limit else "open"
        await self.event(name, "paper", {"setup": sig.setup, "side": side, "size": size,
                                         "price": sig.price, "stop": sig.stop, "mode":
                                         p.entry_mode, "target": target})  # fmt: skip

    async def paper_follow_up(self, name: str, p: MtfParams, st: RunState) -> None:
        """Simulated exchange: fill the limit, trigger the stop, on 1m candles not yet seen
        (the forming candle excluded). Stop wins when a candle touches the entry and the stop."""
        t = await self.pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", st.paper_trade_id)
        if t is None or t["closed_at"] is not None:
            self.reset(st)  # closed elsewhere (e.g. by hand)
            return
        mark = await self.has_mark(st.symbol)
        rows = await self.pool.fetch(
            "SELECT ts, high, low FROM candles WHERE symbol = $1 AND resolution = '1m'"
            " AND is_mark = $2 AND ts >= $3 ORDER BY ts",
            st.symbol,
            mark,
            datetime.fromtimestamp(st.paper_seen, UTC),
        )
        bars = [(int(r["ts"].timestamp()), float(r["high"]), float(r["low"])) for r in rows][:-1]
        long = st.side == 1
        for ts, high, low in bars:
            st.paper_seen = ts + 60
            if st.phase == "entry":
                if ts >= st.entry_deadline:
                    break
                if not ((low <= st.entry_price) if long else (high >= st.entry_price)):
                    continue
                st.phase = "open"
                await self.pool.execute(
                    "UPDATE bot_trades SET filled_at = $2 WHERE id = $1",
                    st.paper_trade_id,
                    datetime.fromtimestamp(ts, UTC),
                )
                await self.event(name, "filled", {"size": st.size, "side": st.side,
                                                  "stop": st.stop, "paper": True})  # fmt: skip
            if st.phase == "open" and ((low <= st.stop) if long else (high >= st.stop)):
                moved = (st.stop - (st.entry_price - st.side * st.r_dist)) * st.side > 1e-9
                await self.paper_close(name, st, Decimal(str(st.stop)),
                                       "trail" if moved else "sl", "stop hit")  # fmt: skip
                return
        if st.phase == "entry" and self.clock() >= st.entry_deadline:
            await Bot(self.pool, self.bus).close_trade(t, "cancelled", None,
                                                        "limit not filled in time")  # fmt: skip
            await self.event(name, "skip", {"why": f"entry not filled within {p.limit_bars}"
                                            " bars", "paper": True})  # fmt: skip
            self.reset(st)

    async def paper_close(
        self, name: str, st: RunState, price: Decimal, result: str, why: str, market: bool = False
    ) -> None:
        t = await self.pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", st.paper_trade_id)
        if t is not None and t["closed_at"] is None:
            await Bot(self.pool, self.bus).close_trade(t, result, price, why, market=market)
        await self.event(name, "exit", {"why": why, "price": float(price), "paper": True})
        self.reset(st)

    # ------------------------------------------------------------------ helpers

    async def size_for(self, p: MtfParams, price: float, stop: float) -> tuple[int, str]:
        try:
            product = self.products.by_symbol(p.symbol)
        except Exception:
            return 0, f"unknown product {p.symbol}"
        cv = float(product.contract_value or 0)
        dist = abs(price - stop)
        if cv <= 0 or dist <= 0:
            return 0, "no contract value or stop distance"
        limits = await LimitStore(self.pool).load(None)
        eq, _ = await equity(self.pool, limits.pnl_asset, datetime.now(UTC))
        if eq is None or eq <= 0:
            return 0, "no wallet equity known yet"
        risk_usd = float(eq) * min(p.risk_pct, MAX_RISK_PCT) / 100  # never above 1 % a trade
        size = min(math.floor(risk_usd / (dist * cv)), p.max_contracts)
        return size, f"risk {risk_usd:.2f} USD / stop {dist:.2f} too small for one contract"

    async def state_of(self, name: str) -> str | None:
        state: str | None = await self.pool.fetchval(
            "SELECT state FROM strategies WHERE name = $1", name
        )
        return state

    async def position(self, symbol: str) -> int:
        v = await self.pool.fetchval(
            "SELECT COALESCE(sum(size), 0) FROM positions WHERE symbol = $1", symbol
        )
        return int(v or 0)

    async def order_open(self, order_id: int | None) -> bool:
        if not order_id:
            return False
        state = await self.pool.fetchval("SELECT state FROM orders WHERE id = $1", order_id)
        return state in OPEN_ORDER_STATES or state is None  # unknown yet: assume still open

    async def has_mark(self, symbol: str) -> bool:
        return bool(
            await self.pool.fetchval(
                "SELECT 1 FROM candles WHERE symbol = $1 AND resolution = '1m' AND is_mark"
                " AND ts > now() - interval '1 day' LIMIT 1",
                symbol,
            )
        )

    async def submit(self, name: str, action: Action, symbol: str, key: str, **params: Any) -> Any:
        origin = f"strategy:{name}"
        try:
            intent = OrderIntent.create(origin, action, symbol, idempotency_key=key[:128], **params)
        except ValueError as e:
            await self.event(name, "error", {"why": "invalid order", "detail": str(e)[:300]})
            return None
        rec, created = await submit_intent(self.pool, self.bus, intent, actor=origin)
        if created:
            self.stats["orders"] += 1
        return rec

    def reset(self, st: RunState) -> None:
        last = st.last_bar
        st.__dict__.update(asdict(RunState()))
        st.last_bar = last

    async def save(self, name: str, st: RunState) -> None:
        await self.pool.execute(
            "INSERT INTO strategy_state (name, state, updated_at) VALUES ($1, $2::jsonb, now())"
            " ON CONFLICT (name) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
            name,
            jsonx.dumps(asdict(st)).decode(),
        )

    async def event(self, name: str, kind: str, detail: dict[str, Any]) -> None:
        await self.pool.execute(
            "INSERT INTO strategy_events (name, kind, detail) VALUES ($1, $2, $3::jsonb)",
            name,
            kind,
            jsonx.dumps(detail, default=str).decode(),
        )
        log.info("strategy %s: %s %s", name, kind, detail)
        if kind in ("entry", "exit", "error") or (kind == "skip" and "refused" in str(detail)):
            await self.bus.publish_json(
                ALERTS,
                f"strategy.{kind}",
                {
                    "severity": "important" if kind != "error" else "critical",
                    "title": f"Strategy {name}: {kind}",
                    "strategy": name,
                    **detail,
                },
            )


def _order_id(result: Any) -> int | None:
    if isinstance(result, str | bytes):
        result = jsonx.loads(result)
    if isinstance(result, dict):
        o = result.get("order")
        if isinstance(o, dict) and o.get("id") is not None:
            return int(o["id"])
    return None


__all__ = [
    "RUNNERS",
    "TRADING_STATES",
    "RunState",
    "StrategyRunner",
    "closed_bar_start",
]
