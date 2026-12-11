"""Bar-by-bar backtester for signal strategies (PLAN.md §10 step 2, first version).

Fills and costs:
- market entries fill at the next bar's open plus slippage and pay the taker fee; limit
  entries rest at the signal bar's close for `limit_bars` bars, fill only if price trades
  back to them (at the open if it gaps past), pay the maker fee and no slippage, and are
  cancelled if a bar opens beyond the stop or time runs out;
- stops are stop-market orders: filled at the stop (or the open, if the bar gaps through it)
  plus slippage, taker fee;
- targets are resting limit orders: filled at the target, maker fee, no slippage;
- if one bar reaches both the stop and the target, the stop is assumed first (pessimistic);
- fees include 18% GST on the fee, as Delta India charges.
Exits: target at `rr` x risk (0 = none), stop moved to break-even after `breakeven_r` R,
optional ATR trailing stop once `trail_after_r` R in profit, the higher-timeframe trend
turning against the trade, or `max_hold_bars`.
Sizing: risk a fixed share of equity per trade (stop distance x contracts), whole contracts,
capped by `max_leverage`. One position at a time.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from engine.strategies.mtf import Evaluation, MtfParams, Signal
from engine.strategies.ta import Bar, isna


@dataclass
class Costs:
    taker: float = 0.0005
    maker: float = 0.0002
    gst: float = 0.18
    slippage: float = 0.0002  # fraction of price per market/stop fill
    contract_value: float = 0.001  # BTCUSD: 1 contract = 0.001 BTC


def sim_config(p: MtfParams, **kw: object) -> SimConfig:
    """Simulator settings from the strategy's own execution settings."""
    return SimConfig(
        entry_mode=p.entry_mode,
        limit_bars=p.limit_bars,
        rr=p.rr,
        breakeven_r=p.breakeven_r,
        trail_atr=p.trail_atr,
        trail_after_r=p.trail_after_r,
        max_hold_bars=p.max_hold_bars,
        exit_on_htf_flip=p.exit_on_htf_flip,
        **kw,  # type: ignore[arg-type]
    )


@dataclass
class SimConfig:
    equity: float = 10_000.0
    risk_pct: float = 1.0
    compound: bool = False  # False: risk a share of the starting equity (comparable periods)
    max_leverage: float = 10.0
    entry_mode: str = "market"  # market | limit
    limit_bars: int = 3
    rr: float = 2.0  # target = entry +/- rr x stop distance; 0 = no target
    breakeven_r: float = 1.0  # 0 = off
    trail_atr: float = 0.0  # trailing stop distance in ATR; 0 = off
    trail_after_r: float = 1.0
    max_hold_bars: int = 480
    exit_on_htf_flip: bool = True
    costs: Costs = field(default_factory=Costs)


@dataclass
class Trade:
    setup: str
    side: int
    entry_bar: int
    entry_time: int
    entry: float
    stop: float
    target: float  # nan = none
    contracts: int
    exit_bar: int = -1
    exit_time: int = 0
    exit: float = 0.0
    reason: str = ""
    fees: float = 0.0
    pnl: float = 0.0  # after fees
    r: float = 0.0  # pnl / initial risk
    r_gross: float = 0.0  # before fees, to see the raw edge


@dataclass
class SimResult:
    trades: list[Trade]
    equity_curve: list[tuple[int, float]]  # (time, equity) after each closed trade
    start_equity: float
    end_equity: float


def simulate(bars: Sequence[Bar], ev: Evaluation, cfg: SimConfig) -> SimResult:
    c = cfg.costs
    equity = cfg.equity
    curve: list[tuple[int, float]] = []
    trades: list[Trade] = []
    pos: Trade | None = None
    risk0 = r_dist = best = 0.0
    be_done = False
    order: tuple[Signal, int] | None = None  # (signal, first bar it can fill on)

    def fee(price: float, contracts: int, rate: float) -> float:
        return price * contracts * c.contract_value * rate * (1 + c.gst)

    def close(tr: Trade, i: int, price: float, reason: str, maker: bool) -> None:
        nonlocal equity, pos
        tr.exit_bar, tr.exit_time, tr.exit, tr.reason = i, bars[i].time, price, reason
        tr.fees += fee(price, tr.contracts, c.maker if maker else c.taker)
        gross = (price - tr.entry) * tr.side * tr.contracts * c.contract_value
        tr.pnl = gross - tr.fees
        tr.r = tr.pnl / risk0 if risk0 else 0.0
        tr.r_gross = gross / risk0 if risk0 else 0.0
        equity += tr.pnl
        curve.append((bars[i].time, equity))
        trades.append(tr)
        pos = None

    def open_trade(sig: Signal, i: int, entry: float, maker: bool) -> None:
        nonlocal pos, risk0, r_dist, be_done, best
        dist = (entry - sig.stop) * sig.side
        if dist <= 0:
            return
        base = equity if cfg.compound else cfg.equity
        contracts = math.floor(base * cfg.risk_pct / 100 / (dist * c.contract_value))
        cap = math.floor(equity * cfg.max_leverage / (entry * c.contract_value))
        contracts = min(contracts, cap)
        if contracts < 1:
            return
        target = entry + sig.side * cfg.rr * dist if cfg.rr > 0 else math.nan
        pos = Trade(sig.setup, sig.side, i, bars[i].time, entry, sig.stop, target, contracts)
        pos.fees = fee(entry, contracts, c.maker if maker else c.taker)
        risk0, r_dist, be_done, best = dist * contracts * c.contract_value, dist, False, entry

    for i, b in enumerate(bars):
        # 1) entries
        if order is not None and pos is None and i >= order[1]:
            sig, first = order
            if cfg.entry_mode == "market":
                open_trade(sig, i, b.open * (1 + sig.side * c.slippage), maker=False)
                order = None
            else:
                long = sig.side == 1
                gapped_stop = b.open <= sig.stop if long else b.open >= sig.stop
                touched = b.low <= sig.price if long else b.high >= sig.price
                if gapped_stop:
                    order = None
                elif touched:
                    fill = min(b.open, sig.price) if long else max(b.open, sig.price)
                    open_trade(sig, i, fill, maker=True)
                    order = None
                elif i - first + 1 >= cfg.limit_bars:
                    order = None

        # 2) manage the open position within this bar
        if pos is not None:
            side = pos.side
            hit_stop = (b.low <= pos.stop) if side == 1 else (b.high >= pos.stop)
            hit_tgt = not isna(pos.target) and (
                (b.high >= pos.target) if side == 1 else (b.low <= pos.target)
            )
            if hit_stop:
                gap = (b.open < pos.stop) if side == 1 else (b.open > pos.stop)
                px = (b.open if gap else pos.stop) * (1 - side * c.slippage)
                reason = "stop"
                if (pos.stop - pos.entry) * side >= 0:
                    reason = "trail" if cfg.trail_atr > 0 else "breakeven"
                close(pos, i, px, reason, maker=False)
            elif hit_tgt:
                close(pos, i, pos.target, "target", maker=True)
            else:
                best = max(best, b.high) if side == 1 else min(best, b.low)
                gain = (best - pos.entry) * side
                if cfg.breakeven_r > 0 and not be_done and gain >= cfg.breakeven_r * r_dist:
                    be = pos.entry * (1 + side * 2 * c.taker * (1 + c.gst))
                    pos.stop = max(pos.stop, be) if side == 1 else min(pos.stop, be)
                    be_done = True
                a = ev.atr[i] if i < len(ev.atr) else math.nan
                if cfg.trail_atr > 0 and gain >= cfg.trail_after_r * r_dist and not isna(a):
                    trail = best - side * cfg.trail_atr * a
                    pos.stop = max(pos.stop, trail) if side == 1 else min(pos.stop, trail)
                flip = cfg.exit_on_htf_flip and ev.htf_trend[i] == -side
                timeout = i - pos.entry_bar >= cfg.max_hold_bars
                if (flip or timeout) and i + 1 < len(bars):
                    px = bars[i + 1].open * (1 - side * c.slippage)
                    close(pos, i + 1, px, "htf_flip" if flip else "timeout", maker=False)
                    continue

        # 3) a new signal on this closed bar: order from the next bar on
        sig_i = ev.signals[i]
        if pos is None and order is None and sig_i is not None:
            order = (sig_i, i + 1)

    if pos is not None:
        close(pos, len(bars) - 1, bars[-1].close, "end", maker=False)
    return SimResult(trades, curve, cfg.equity, equity)
