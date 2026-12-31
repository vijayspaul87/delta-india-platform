"""The stop alert: the stop of a running STRONG has moved (owner, 2026-12-31: a trade taken by hand
on Delta keeps its first stop, and nothing said that the plan's stop had moved past the entry).

One alert when the stop passes the entry, and one for every further move as big as the first risk;
never in between, and never for a stop the price has gone through already. Words only: it moves no
stop, places and closes nothing. It says where the owner's own stop on Delta is, if
there is one."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import strongsignals
from engine.common.trading.livepnl import NAMES
from engine.common.trading.streams import ALERTS
from engine.strategies.registry import CALM_STRATEGY

log = logging.getLogger(__name__)

KIND = "strong.stop"  # not "signal.": it is no trade idea, so "STRONG only" never holds it
KEEP_S = 90 * 86400
FRESH = timedelta(minutes=10)  # an older price says nothing about now


def step(s: dict[str, Any]) -> int | None:
    """0 once the stop is at the entry or better, then +1 for each further first risk."""
    kept = (s["stop"] - s["entry"]) * (1 if s["side"] == "buy" else -1)
    risk = abs(s["entry"] - s["stop0"])
    return None if kept < 0 or risk <= 0 else int(kept / risk)


async def _own_stop(pool: Any, symbol: str, side: str) -> tuple[bool, float | None]:
    """(is the owner in this trade's direction, the price of their stop order on Delta)."""
    size = await pool.fetchval(
        "SELECT size FROM positions WHERE symbol = $1 AND size <> 0", symbol
    )  # fmt: skip
    if not size or (size > 0) != (side == "buy"):
        return False, None
    px = await pool.fetchval(
        "SELECT stop_price FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
        " AND stop_order_type = 'stop_loss_order' AND side = $2 ORDER BY created_at DESC LIMIT 1",
        symbol, "sell" if side == "buy" else "buy",
    )  # fmt: skip
    return True, None if px is None else float(px)


def alert(symbol: str, s: dict[str, Any], price: float, mine: bool,
          own: float | None) -> dict[str, Any]:  # fmt: skip
    name, buy = NAMES.get(symbol, symbol), s["side"] == "buy"
    word, d = ("BUY", 1) if buy else ("SELL", -1)
    kept = (s["stop"] - s["entry"]) * d
    if not mine:
        you = "If you took it by hand, move your own stop there: the app does not move it."
    elif own is None:
        you = f"You are in {name} and I see no stop order of yours on Delta: check it now."
    elif (own - s["stop"]) * d >= 0:
        you = f"Your own stop on Delta is {own:,.1f}: nothing to do."
    else:
        you = (f"Your own stop on Delta is still {own:,.1f}. To follow the plan, move it to"
               f" {s['stop']:,.1f}.")  # fmt: skip
    return {
        "severity": "important", "agent": f"stop:{symbol}:{s['time']}:{step(s)}", "symbol": symbol,
        "title": f"🔒 {name}: the STRONG {word}'s stop is now {s['stop']:,.1f}",
        "body": f"STRONG {word} from {s['entry']:,.1f}, price {price:,.1f}. At that stop it keeps"
        f" {kept:,.1f} points before fees.\n{you}",
    }  # fmt: skip


async def _one(pool: Any, bus: Any, sym: str, now: datetime) -> bool:
    going = [x for x in await strongsignals.signals(pool, sym, now=now) if x["status"] == "open"]
    if not going or (n := step(going[-1])) is None:
        return False
    s, d = going[-1], 1 if going[-1]["side"] == "buy" else -1
    last = await pool.fetchrow(
        "SELECT ts, close FROM candles WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark"
        " AND ts <= $2 ORDER BY ts DESC LIMIT 1",
        sym, now,
    )  # fmt: skip
    if last is None or now - last["ts"] > FRESH or (float(last["close"]) - s["stop"]) * d <= 0:
        return False
    key = f"{bus.prefix}strong:stop:{sym}:{s['time']}"
    said = await bus.redis.get(key)
    if said is not None and int(said) >= n:
        return False
    # sent first, remembered after: a failed send is tried again
    mine, own = await _own_stop(pool, sym, s["side"])
    await bus.publish_json(ALERTS, KIND, alert(sym, s, float(last["close"]), mine, own))
    await bus.redis.set(key, str(n), ex=KEEP_S)
    return True


async def check(pool: Any, bus: Any, now: datetime | None = None) -> list[str]:
    """Once a minute, for every symbol with a running STRONG."""
    now, sent = now or datetime.now(UTC), []
    for r in await pool.fetch(
        "SELECT symbol FROM market_calls WHERE source = 'signal.strong' AND outcome IS NULL"
        " AND created_at > $1 UNION SELECT symbol FROM bot_trades WHERE mode = 'paper'"
        " AND strategy = $2 AND closed_at IS NULL",
        now - timedelta(days=strongsignals.DAYS), CALM_STRATEGY,
    ):  # fmt: skip
        try:
            if await _one(pool, bus, r["symbol"], now):
                sent.append(r["symbol"])
        except Exception:
            log.exception("stop alert failed: %s", r["symbol"])
    return sent
