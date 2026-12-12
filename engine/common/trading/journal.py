"""Trade journal: group fills into trades and explain each one in plain words.

A trade starts when a symbol's position leaves zero and ends when it returns to zero; a fill
that flips the position closes one trade and opens the next (split across both). Everything
here is pure: the API gathers the rows (fills, orders, intents, webhook deliveries, strategy
events, prices) and these functions turn them into numbers and sentences.

PnL is gross of fees and funding; fees are estimated from the product's commission rates and
each fill's maker/taker role (Delta's fill fee is not stored yet).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

D0 = Decimal(0)


@dataclass
class Leg:
    """One fill (or the part of it) inside a trade."""

    fill: dict[str, Any]  # fill_id, order_id, origin, side, size, price, role, reason, ts
    size: Decimal  # contracts of this fill that belong to this trade
    kind: str  # open | add | reduce | close


@dataclass
class Trade:
    symbol: str
    direction: int  # +1 long, -1 short
    legs: list[Leg] = field(default_factory=list)
    pos: Decimal = D0
    max_size: Decimal = D0

    @property
    def key(self) -> str:
        return str(self.legs[0].fill["fill_id"])

    @property
    def opened_at(self) -> datetime:
        return self.legs[0].fill["ts"]  # type: ignore[no-any-return]

    @property
    def closed(self) -> bool:
        return self.pos == 0

    @property
    def closed_at(self) -> datetime | None:
        return self.legs[-1].fill["ts"] if self.closed else None

    def _avg(self, entry: bool) -> Decimal | None:
        legs = [g for g in self.legs if (g.kind in ("open", "add")) == entry]
        qty = sum((g.size for g in legs), D0)
        if not qty:
            return None
        return sum((g.size * Decimal(str(g.fill["price"])) for g in legs), D0) / qty

    @property
    def entry_price(self) -> Decimal | None:
        return self._avg(True)

    @property
    def exit_price(self) -> Decimal | None:
        return self._avg(False)

    @property
    def exit_size(self) -> Decimal:
        return sum((g.size for g in self.legs if g.kind in ("reduce", "close")), D0)


def group_trades(fills: list[dict[str, Any]]) -> list[Trade]:
    """fills sorted by time (ties by fill id). Returns trades oldest first."""
    out: list[Trade] = []
    cur: dict[str, Trade] = {}
    for f in fills:
        sym = f["symbol"]
        sign = 1 if f["side"] == "buy" else -1
        left = Decimal(str(f["size"]))
        while left > 0:
            t = cur.get(sym)
            if t is None or t.closed:
                t = Trade(sym, sign)
                cur[sym] = t
                out.append(t)
            if sign == t.direction:
                t.legs.append(Leg(f, left, "open" if not t.legs else "add"))
                t.pos += left * sign
                t.max_size = max(t.max_size, abs(t.pos))
                left = D0
                continue
            take = min(left, abs(t.pos))
            t.pos += take * sign
            t.legs.append(Leg(f, take, "close" if t.pos == 0 else "reduce"))
            left -= take
    return out


def pnl(trade: Trade, cv: Decimal, inverse: bool = False) -> Decimal | None:
    """Realized PnL (gross) of the part closed so far."""
    e, x = trade.entry_price, trade.exit_price
    if e is None or x is None:
        return None
    q = trade.exit_size
    if inverse:
        return q * cv * (1 / e - 1 / x) * trade.direction
    return q * cv * (x - e) * trade.direction


def est_fees(trade: Trade, cv: Decimal, maker: Decimal, taker: Decimal) -> Decimal:
    total = D0
    for g in trade.legs:
        rate = maker if g.fill.get("role") == "maker" else taker
        total += g.size * cv * Decimal(str(g.fill["price"])) * rate
    return total


def excursions(
    trade: Trade, highs_lows: list[tuple[Decimal, Decimal]]
) -> tuple[Decimal | None, Decimal | None]:
    """Best and worst price reached while the trade was open, from bar (high, low) pairs:
    for a long the best is the highest high; for a short the lowest low."""
    if not highs_lows:
        return None, None
    hi = max(h for h, _ in highs_lows)
    lo = min(lo for _, lo in highs_lows)
    return (hi, lo) if trade.direction > 0 else (lo, hi)


# ------------------------------------------------------------------ explanations


def _p(x: Decimal | float | None, tick: Decimal | None = None) -> str:
    if x is None:
        return "—"
    v = Decimal(str(x))
    if tick and tick > 0:
        places = max(0, -tick.normalize().as_tuple().exponent)  # type: ignore[operator]
        return f"{v:,.{places}f}"
    return f"{v:,.2f}"


def _usd(x: Decimal | None) -> str:
    if x is None:
        return "—"
    return f"{'+' if x > 0 else '-' if x < 0 else ''}{abs(x):,.2f} USD"


def duration(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s}s" if s and m < 10 else f"{m}m"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h}h {m}m"
    d, h = divmod(h, 24)
    return f"{d}d {h}h"


def cause(
    leg: Leg,
    order: dict[str, Any] | None,
    intent: dict[str, Any] | None,
    delivery: dict[str, Any] | None,
    strategy_event: dict[str, Any] | None,
    tick: Decimal | None = None,
) -> dict[str, str]:
    """Who or what made this fill happen: {source, text}."""
    f = leg.fill
    reason = (f.get("reason") or "").lower()
    if reason in ("liquidation", "adl"):
        word = "liquidated" if reason == "liquidation" else "auto-deleveraged"
        return {"source": reason, "text": f"The exchange {word} the position."}
    stop_type = (order or {}).get("stop_order_type") or ""
    stop_px = (order or {}).get("stop_price")
    if stop_type == "stop_loss_order":
        return {
            "source": "stop_loss",
            "text": f"The stop-loss at {_p(stop_px, tick)} triggered.",
        }
    if stop_type == "take_profit_order":
        return {
            "source": "take_profit",
            "text": f"The take-profit at {_p(stop_px, tick)} triggered.",
        }
    origin = str(
        (intent or {}).get("origin") or f.get("origin") or (order or {}).get("origin") or ""
    )
    action = (intent or {}).get("action") or ""
    params = (intent or {}).get("params") or {}
    if origin.startswith("webhook:"):
        name = origin.split(":", 1)[1]
        msg = (delivery or {}).get("payload") or {}
        what = msg.get("action") or action
        when = msg.get("time") or msg.get("timenow")
        extra = f" (bar time {when})" if when else ""
        return {
            "source": "tradingview",
            "text": f"TradingView alert “{name}” sent “{what}”{extra}.",
        }
    if origin.startswith("strategy:"):
        name = origin.split(":", 1)[1]
        detail = (strategy_event or {}).get("detail") or {}
        why = detail.get("reason") or detail.get("why") or (strategy_event or {}).get("kind")
        return {
            "source": "strategy",
            "text": f"Strategy “{name}” {('acted on: ' + str(why)) if why else 'sent the order'}.",
        }
    if origin == "system":
        return {"source": "kill_switch", "text": "The kill switch closed it."}
    if origin == "manual":
        if action == "close_position":
            pct = params.get("percent")
            return {
                "source": "manual",
                "text": f"You closed {'it' if str(pct) in ('100', 'None') else f'{pct}%'} "
                "from the app.",
            }
        if action == "close_all":
            return {"source": "manual", "text": "You closed all positions from the app."}
        kind = str(params.get("kind") or (order or {}).get("order_type") or "")
        kind = kind.removesuffix("_order").replace("_", " ")
        return {
            "source": "manual",
            "text": f"You placed a {kind + ' ' if kind else ''}order from the app.",
        }
    if order is None and intent is None:
        return {
            "source": "external",
            "text": "This order was not placed through TradeArena (e.g. on Delta's website).",
        }
    return {"source": origin or "unknown", "text": f"Order from “{origin or 'unknown'}”."}


def observations(
    *,
    direction: int,
    result: Decimal | None,
    best_usd: Decimal | None,
    worst_usd: Decimal | None,
    stop_risk_usd: Decimal | None,
    seconds: float | None,
    entry_slip_pct: Decimal | None,
    exit_source: str | None,
    fees: Decimal,
) -> list[str]:
    """A few short, factual remarks worth reviewing (not advice)."""
    out: list[str] = []
    if result is not None and best_usd is not None and best_usd > 0:
        kept = result / best_usd if best_usd else None
        if result < 0 < best_usd and best_usd > 2 * fees:
            out.append(
                f"It was up {_usd(best_usd)} at best but ended at {_usd(result)}: a winner that "
                "turned into a loser."
            )
        elif kept is not None and Decimal("0") <= kept < Decimal("0.5"):
            out.append(
                f"Kept {int(kept * 100)}% of the best open profit ({_usd(best_usd)}); a trailing "
                "stop or a take-profit would have locked in more."
            )
    if stop_risk_usd is None and exit_source not in ("stop_loss",):
        out.append("No stop-loss was attached to the entry.")
    if (
        worst_usd is not None
        and stop_risk_usd is not None
        and stop_risk_usd > 0
        and -worst_usd > stop_risk_usd * Decimal("1.2")
    ):
        out.append(
            "The worst move went past the planned stop risk: check the stop actually rested."
        )
    if entry_slip_pct is not None and entry_slip_pct > Decimal("0.1"):
        out.append(f"Entry filled {entry_slip_pct:.2f}% worse than the mark at the request.")
    if seconds is not None and seconds < 60:
        out.append("Held for under a minute.")
    if result is not None and result > 0 and fees > result / 2:
        out.append(f"Estimated fees ({_usd(fees)}) took more than half of the gross profit.")
    if exit_source in ("liquidation", "adl"):
        out.append("Closed by the exchange: leverage too high for the move, or no stop.")
    return out
