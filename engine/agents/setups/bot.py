"""The trade book's manager: paper sizes, exits, fees, and closing every open trade that no
strategy runner looks after (idea paper trades, Jarvis's paper book, and trades left open by
bots that were removed).

  paper  simulated on live prices: a virtual market fill at the entry, then SL / TP checked on
         1m candles (stop first when one candle touches both); fees counted (taker entry and
         stop, maker take-profit). No orders are sent.
  live   a trade left open by a removed bot: its bracket sits on Delta; the row is closed when
         the position is gone.

Nothing here opens a trade by itself. Paper size = risk / (stop points x $ per point per lot)
(bot_config.risk_usd, at most 1 % of equity). Every open and close goes to the ALERTS stream.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.fx import inr, usd_inr
from engine.common.trading.limits import LimitStore
from engine.common.trading.models import Action, OrderIntent
from engine.common.trading.streams import ALERTS, submit_intent
from engine.strategies.registry import (
    AI_IDEA,
    CALM_STRATEGY,
    CONVICTION_STRATEGY,
    WIDE_STRATEGY,
    strategy_name,
)

log = logging.getLogger("bot")
D = Decimal
# paper trades in bot_trades that are not the bot's: the idea types' and the autopilot's (their
# own records and caps; never the bot's trades today or its daily cap)
NOT_BOT = [
    "confluence",
    "confluence_strong",
    "club_pullback",
    "frvp_poc",
    "missed_near",  # removed bots:
    "missed_reversal",
    "missed_retest",
    "missed_failed",
    "smc_15m",
    "smc_60m",  # their history
    WIDE_STRATEGY,
    CONVICTION_STRATEGY,
    CALM_STRATEGY,
    "autopilot",
    "jarvis",
    AI_IDEA + "%",  # read with LIKE; the other names match themselves
]


def bot_size(risk_usd: D, stop_points: D, usd_per_point_per_lot: D, max_size: int) -> int:
    """Lots so that the stop loses about risk_usd (rounded down), capped by max order size."""
    if stop_points <= 0 or usd_per_point_per_lot <= 0:
        return 0
    return min(int(risk_usd / (stop_points * usd_per_point_per_lot)), max_size)


def far_target(side: str, entry: D) -> D:
    """The target stored for a trade that has none (its exits are a trailing stop, a trend
    change): a price it cannot reach. The entry itself must never be stored as the target."""
    return entry * 10 if side == "buy" else entry / 10


def no_target(entry: Any, target: Any) -> bool:
    """True when the stored target only says "none" (`far_target`)."""
    e, t = float(entry), float(target)
    return t >= e * 5 or t <= e / 5


def bad_levels(side: str, entry: D, stop: D, target: D) -> str | None:
    """Why a new trade's stop or target makes no sense (wrong side of the entry, or on it)."""
    d = 1 if side == "buy" else -1
    if (entry - stop) * d <= 0:
        return f"stop {stop} is not on the losing side of the entry {entry}"
    if (target - entry) * d <= 0:
        return f"target {target} is not on the winning side of the entry {entry}"
    return None


RISK_CAP_PCT = D("0.01")  # never more than 1 % of the account's equity on one trade


async def capped_risk(pool: Any, risk_usd: D) -> D:
    """The per-trade risk, never above 1 % of the latest USD equity (when one is stored)."""
    eq = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = 'USD' ORDER BY ts DESC LIMIT 1"
    )
    if eq is not None and D(eq) > 0:
        return min(risk_usd, (D(eq) * RISK_CAP_PCT).quantize(D("0.01")))
    return risk_usd


def paper_exit(side: str, sl: D, tp: D, bars: list[tuple[D, D]]) -> tuple[str, D] | None:
    """First (result, price) hit by 1m bars (high, low) after the entry; the stop wins when a
    bar touches both (we cannot know which came first)."""
    long = side == "buy"
    for high, low in bars:
        if (low <= sl) if long else (high >= sl):
            return "sl", sl
        if (high >= tp) if long else (low <= tp):
            return "tp", tp
    return None


IDEA_BE_R = 0.8  # idea paper trades: the stop goes to entry once price is this many R ahead


def paper_exit_be(
    side: str, entry: D, sl: D, tp: D, be_r: D, risk_pts: D, bars: list[tuple[D, D]]
) -> tuple[str | None, D | None, D]:
    """Stop, target, and the stop to entry once price reaches +be_r R (from the next candle
    on; the stop wins a candle touching both). Returns (result, price, current stop); result
    'trail' when the moved stop is hit."""
    long = side == "buy"
    d = 1 if long else -1
    stop = sl
    moved = (stop - entry) * d >= 0
    trigger = entry + d * be_r * risk_pts
    for high, low in bars:
        if (low <= stop) if long else (high >= stop):
            return ("trail" if moved else "sl"), stop, stop
        if (high >= tp) if long else (low <= tp):
            return "tp", tp, stop
        if not moved and ((high >= trigger) if long else (low <= trigger)):
            stop, moved = entry, True
    return None, None, stop


def paper_exit_trail(
    side: str, entry: D, tp: D, trail: dict[str, Any], bars: list[tuple[D, D]]
) -> tuple[str | None, D | None, D]:
    """Replay a strategy's exits on 1m bars (high, low): stop (original, then break-even and
    the trailing stop, ATR fixed at entry), target. Returns (result, price, current stop);
    result None while open. A bar is checked against the stop before it can move it, and the
    stop wins when a bar touches both (as in the backtester)."""
    long = side == "buy"
    d = 1 if long else -1
    stop = D(str(trail["stop0"]))
    r_dist = abs(entry - stop)
    atr, mult = D(str(trail.get("atr") or 0)), D(str(trail.get("mult") or 0))
    after_r, be_r = D(str(trail.get("after_r") or 0)), D(str(trail.get("be_r") or 0))
    best = entry
    for high, low in bars:
        if (low <= stop) if long else (high >= stop):
            moved = (stop - D(str(trail["stop0"]))) * d > 0
            return ("trail" if moved else "sl"), stop, stop
        if (high >= tp) if long else (low <= tp):
            return "tp", tp, stop
        best = max(best, high) if long else min(best, low)
        gain = (best - entry) * d
        if be_r > 0 and gain >= be_r * r_dist and (entry - stop) * d > 0:
            stop = entry
        if mult > 0 and atr > 0 and gain >= after_r * r_dist:
            t = best - d * mult * atr
            if (t - stop) * d > 0:
                stop = t
    return None, None, stop


def paper_fill(side: str, entry: D, bars: list[tuple[D, D]]) -> int | None:
    """Index of the first 1m bar (high, low) that reaches a resting limit at `entry`."""
    for i, (high, low) in enumerate(bars):
        if (low <= entry) if side == "buy" else (high >= entry):
            return i
    return None


def trade_pnl(
    side: str, entry: D, exit_: D, size: int, cv: D, maker: D, taker: D, result: str
) -> tuple[D, D]:
    """(net PnL, fees) in USD for a linear contract."""
    d = 1 if side == "buy" else -1
    coins = D(size) * cv
    gross = (exit_ - entry) * d * coins
    fees = coins * entry * taker + coins * exit_ * (maker if result == "tp" else taker)
    return (gross - fees).quantize(D("0.0001")), fees.quantize(D("0.0001"))


class Bot:
    def __init__(
        self,
        pool: Any,
        bus: RedisBus,
        paper_contracts: int = 0,
    ) -> None:
        self.pool = pool
        self.bus = bus
        self.paper_contracts = paper_contracts  # paper trades: this many contracts (0 = by risk)

    async def config(self) -> dict[str, Any]:
        r = await self.pool.fetchrow("SELECT * FROM bot_config WHERE id = 1")
        return dict(r) if r else {}

    async def _product(self, symbol: str) -> tuple[D, D, D]:
        r = await self.pool.fetchrow(
            "SELECT contract_value, raw FROM products WHERE symbol = $1", symbol
        )
        raw: dict[str, Any] = {}
        if r and r["raw"]:
            raw = json.loads(r["raw"]) if isinstance(r["raw"], str) else dict(r["raw"])
        cv = D(r["contract_value"]) if r and r["contract_value"] else D(1)
        return (
            cv,
            D(str(raw.get("maker_commission_rate") or "0.0002")),
            D(str(raw.get("taker_commission_rate") or "0.0005")),
        )

    async def _today(self, mode: str) -> tuple[int, D]:
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        r = await self.pool.fetchrow(
            "SELECT count(*) AS n, coalesce(sum(pnl_usd), 0) AS pnl"
            " FROM bot_trades_shown"
            " WHERE mode = $1 AND opened_at >= $2 AND NOT (strategy LIKE ANY($3::text[]))"
            " AND result IS DISTINCT FROM 'refused' AND result IS DISTINCT FROM 'cancelled'",
            mode,
            start,
            NOT_BOT,
        )
        return int(r["n"]), D(r["pnl"])

    async def manage(self) -> list[dict[str, Any]]:
        """Close open trades that hit SL / TP (paper) or whose position is gone (live)."""
        closed = []
        for t in await self.pool.fetch(
            "SELECT * FROM bot_trades WHERE closed_at IS NULL AND NOT runner_managed"
        ):  # strategy paper trades are run by the strategy runner itself
            if t["entry_kind"] == "limit" and t["filled_at"] is None:
                pend = self._pending_paper if t["mode"] == "paper" else self._pending_live
                res = await pend(t)
            else:
                res = await (
                    self._manage_paper(t) if t["mode"] == "paper" else self._manage_live(t)
                )
            if res:
                closed.append(res)
        return closed

    async def _bars(self, symbol: str, start: datetime) -> list[tuple[datetime, D, D]]:
        return [
            (r["ts"], D(r["high"]), D(r["low"]))
            for r in await self.pool.fetch(
                "SELECT ts, high, low FROM candles WHERE symbol = $1 AND resolution = '1m'"
                " AND NOT is_mark AND ts >= $2 ORDER BY ts",
                symbol,
                start,
            )
        ]

    async def _pending_paper(self, t: Any) -> dict[str, Any] | None:
        """A paper limit: filled by the first 1m bar (after it was placed, before expiry) that
        reaches the entry; stopped out at once if that bar also reaches the stop."""
        start = t["opened_at"].replace(second=0, microsecond=0) + timedelta(minutes=1)
        bars = [b for b in await self._bars(t["symbol"], start) if b[0] < t["expires_at"]]
        i = paper_fill(t["side"], D(t["entry"]), [(h, low) for _, h, low in bars])
        if i is None:
            if datetime.now(UTC) >= t["expires_at"]:
                return await self._close(t, "cancelled", None, note="limit not filled in time")
            return None
        await self.pool.execute(
            "UPDATE bot_trades SET filled_at = $2 WHERE id = $1", t["id"], bars[i][0]
        )
        await self._filled_alert(t)
        filled = dict(t) | {"filled_at": bars[i][0]}
        sl = D(t["stop_loss"])
        _, high, low = bars[i]
        if (low <= sl) if t["side"] == "buy" else (high >= sl):
            return await self._close(filled, "sl", sl)
        return await self._manage_paper(filled)

    async def _pending_live(self, t: Any) -> dict[str, Any] | None:
        """A live limit: filled when its order is (partly) filled; cancelled at expiry or when
        another position on the symbol appears while it waits (never add to it)."""
        st = await self.pool.fetchrow(
            "SELECT status, reject_reason, error, client_order_id FROM order_intents WHERE id = $1",
            t["intent_id"],
        )
        if st and st["status"] in ("rejected", "failed"):
            return await self._close(
                t, "refused", None, note=str(st["reject_reason"] or st["error"] or "")[:300]
            )
        if not st or st["status"] != "done":
            return None
        o = await self.pool.fetchrow(
            "SELECT state, size, unfilled_size, average_fill_price FROM orders"
            " WHERE intent_id = $1 OR client_order_id = $2 ORDER BY created_at LIMIT 1",
            t["intent_id"],
            st["client_order_id"],
        )
        if o is None:
            return None
        filled = int(D(o["size"]) - D(o["unfilled_size"] or 0))
        if filled > 0:
            if o["state"] == "open":  # partly filled: keep what filled, cancel the rest
                await self._cancel(t, st["client_order_id"])
            await self.pool.execute(
                "UPDATE bot_trades SET filled_at = now(), size = $2,"
                " entry = coalesce($3, entry) WHERE id = $1",
                t["id"],
                filled,
                o["average_fill_price"],
            )
            await self._filled_alert(t)
            return None
        if o["state"] == "cancelled":
            return await self._close(t, "cancelled", None, note="limit cancelled, not filled")
        if o["state"] != "open":
            return None
        if datetime.now(UTC) >= t["expires_at"]:
            await self._cancel(t, st["client_order_id"])
        elif await self.pool.fetchval(
            "SELECT 1 FROM positions WHERE symbol = $1 AND size <> 0", t["symbol"]
        ):
            await self._cancel(t, st["client_order_id"])  # a position opened elsewhere
        return None

    async def _cancel(self, t: Any, client_order_id: str) -> None:
        """Cancel the bot's resting limit (once per trade; the fill check sees the result)."""
        intent = OrderIntent.create(
            "bot",
            Action.CANCEL,
            t["symbol"],
            idempotency_key=f"bot:cancel:{t['id']}",
            client_order_id=client_order_id,
        )
        await submit_intent(self.pool, self.bus, intent, actor="agent:bot")

    async def _filled_alert(self, t: Any) -> None:
        t = await shown(self.pool, t)
        await self.bus.publish_json(
            ALERTS,
            "bot.open",
            {
                "severity": "important",
                "agent": f"bot:{t['id']}:filled",
                "title": f"{'PAPER ' if t['mode'] == 'paper' else 'LIVE '}LIMIT FILLED "
                f"{'LONG' if t['side'] == 'buy' else 'SHORT'} {t['size']} {t['symbol']}"
                f" @ {t['entry']}",
                "side": t["side"],
                "mode": t["mode"],
                "stop_loss": str(t["stop_loss"]),
                "take_profit": str(t["take_profit"]),
                "strategy_name": strategy_name(t.get("strategy")),
                "symbol": t["symbol"],
                "size": t["size"],
                "entry": str(t["entry"]),
            },
        )

    async def _manage_paper(self, t: Any) -> dict[str, Any] | None:
        since = t.get("filled_at") or t["opened_at"]
        start = since.replace(second=0, microsecond=0) + timedelta(minutes=1)
        rows = [
            (r["ts"], D(r["high"]), D(r["low"]), D(r["close"]))
            for r in await self.pool.fetch(
                "SELECT ts, high, low, close FROM candles WHERE symbol = $1 AND resolution = '1m'"
                " AND NOT is_mark AND ts >= $2 ORDER BY ts",
                t["symbol"],
                start,
            )
        ]
        bars = [(high, low) for _, high, low, _ in rows]
        trail = t.get("trail")
        trail = jsonx.loads(trail) if isinstance(trail, str | bytes) else trail
        if trail and "atr" in trail:  # older strategy paper trades: replayed with a fixed ATR
            left = None  # leave when the 4h trend turns (engine/analysis/evolve.py)
            if trail.get("flip"):
                from engine.analysis import evolve

                at = await evolve.turned_now(self.pool, t["symbol"], t["side"], start)
                if at is not None and rows and rows[-1][0].timestamp() >= at:
                    rows = [x for x in rows if x[0].timestamp() < at]
                    bars = [(high, low) for _, high, low, _ in rows]
                    left = rows[-1][3] if rows else D(t["entry"])
            res, price, stop = paper_exit_trail(
                t["side"], D(t["entry"]), D(t["take_profit"]), trail, bars
            )
            if res is None and left is not None:
                return await self._close(t, "closed", left, note="the 4h trend turned", market=True)
            if res is None:
                if stop != D(t["stop_loss"]):  # show the trailed stop (app, SL -> TP bar)
                    await self.pool.execute(
                        "UPDATE bot_trades SET stop_loss = $2 WHERE id = $1", t["id"], stop
                    )
                return None
            if stop != D(t["stop_loss"]):
                await self.pool.execute(
                    "UPDATE bot_trades SET stop_loss = $2 WHERE id = $1", t["id"], stop
                )
            return await self._close(t, res, price)
        lim = await LimitStore(self.pool).load(t["symbol"])
        if lim.trailing_stop:
            return await self._paper_trailing(t, lim)
        if trail and "be_r" in trail:  # an idea paper trade: break-even at +0.8R
            res, price, stop = paper_exit_be(
                t["side"], D(t["entry"]), D(t["stop_loss"]), D(t["take_profit"]),
                D(str(trail["be_r"])), D(str(trail["risk_pts"])), bars,
            )  # fmt: skip
            if stop != D(t["stop_loss"]):
                await self.pool.execute(
                    "UPDATE bot_trades SET stop_loss = $2 WHERE id = $1", t["id"], stop
                )
            return None if res is None else await self._close(t, res, price)
        hit = paper_exit(t["side"], D(t["stop_loss"]), D(t["take_profit"]), bars)
        if hit is None:
            return None
        return await self._close(t, hit[0], hit[1])

    async def _paper_trailing(self, t: Any, lim: Any) -> dict[str, Any] | None:
        """The global trailing stop on a paper bot trade: exactly what TrailManager does to a
        live one. Each cycle: closed 1m candles not seen yet hit the current stop (or the
        target), the best price moves; then the stop trails by the current ATR."""
        from engine.common.trading.trail import candles, current_atr, trail_stop

        long = t["side"] == "buy"
        entry, tp, stop = D(t["entry"]), D(t["take_profit"]), D(t["stop_loss"])
        st = t["trail"]
        st = jsonx.loads(st) if isinstance(st, str | bytes) else dict(st or {})
        if "seen" not in st:
            since = (t["filled_at"] or t["opened_at"]).replace(second=0, microsecond=0)
            st = {"stop0": str(stop), "best": str(entry),
                  "seen": int((since + timedelta(minutes=1)).timestamp())}  # fmt: skip
        stop0, best = D(st["stop0"]), D(st["best"])
        for b in await candles(self.pool, t["symbol"], datetime.fromtimestamp(st["seen"], UTC)):
            st["seen"] = b.time + 60
            hi, lo = D(str(b.high)), D(str(b.low))
            if (lo <= stop) if long else (hi >= stop):
                await self._save_trail(t, st | {"best": str(best)}, stop)
                return await self._close(t, "trail" if stop != stop0 else "sl", stop)
            if (hi >= tp) if long else (lo <= tp):
                await self._save_trail(t, st | {"best": str(best)}, stop)
                return await self._close(t, "tp", tp)
            best = max(best, hi) if long else min(best, lo)
        a = await current_atr(self.pool, t["symbol"], lim.trail_minutes)
        new = trail_stop(long, entry, stop0, best, stop, a, lim.trail_atr, lim.trail_after_r)
        await self._save_trail(t, st | {"best": str(best)}, new if new is not None else stop)
        return None

    async def _save_trail(self, t: Any, st: dict[str, Any], stop: D) -> None:
        await self.pool.execute(
            "UPDATE bot_trades SET trail = $2::jsonb, stop_loss = $3 WHERE id = $1",
            t["id"],
            jsonx.dumps(st).decode(),
            stop,
        )

    async def _manage_live(self, t: Any) -> dict[str, Any] | None:
        st = await self.pool.fetchrow(
            "SELECT status, reject_reason, error FROM order_intents WHERE id = $1", t["intent_id"]
        )
        if st and st["status"] in ("rejected", "failed"):
            return await self._close(
                t, "refused", None, note=str(st["reject_reason"] or st["error"] or "")[:300]
            )
        if not st or st["status"] != "done":
            return None
        since = t["filled_at"] or t["opened_at"]
        if datetime.now(UTC) - since < timedelta(seconds=30):
            return None
        if await self.pool.fetchval(
            "SELECT 1 FROM positions WHERE symbol = $1 AND size <> 0", t["symbol"]
        ):
            return None
        exit_side = "sell" if t["side"] == "buy" else "buy"
        px = await self.pool.fetchval(
            "SELECT price FROM fills WHERE symbol = $1 AND side = $2 AND ts > $3"
            " ORDER BY ts DESC LIMIT 1",
            t["symbol"],
            exit_side,
            since,
        )
        if px is None:
            return None
        px = D(px)
        sl, tp = D(t["stop_loss"]), D(t["take_profit"])
        result = "tp" if abs(px - tp) < abs(px - sl) else "sl"
        if min(abs(px - tp), abs(px - sl)) > abs(tp - sl) * D("0.2"):
            result = "closed"  # closed by hand / the guard / the kill switch
        return await self._close(t, result, px)

    async def close_trade(
        self, t: Any, result: str, price: D | None, note: str | None = None, *, market: bool = False
    ) -> dict[str, Any]:
        """Close a ledger trade (PnL with fees) and post it. `market`: the exit was a market
        order (taker fee) whatever the result label (e.g. a target reached at a bar close)."""
        return await self._close(t, result, price, note, market=market)

    async def _close(
        self,
        t: Any,
        result: str,
        price: D | None,
        note: str | None = None,
        *,
        market: bool = False,
    ) -> dict[str, Any]:
        pnl = fees = None
        if price is not None:
            cv, maker, taker = await self._product(t["symbol"])
            pnl, fees = trade_pnl(t["side"], D(t["entry"]), price, int(t["size"]), cv, maker,
                                  taker, "closed" if market else result)  # fmt: skip
        await self.pool.execute(
            "UPDATE bot_trades SET closed_at = now(), exit_price = $2, result = $3,"
            " pnl_usd = $4, fees_usd = $5, note = $6,"
            # every trade is graded in R (the circuit breaker, the coach and Jarvis's readiness
            # count R; a bot loss without it was invisible to them)
            " r_mult = CASE WHEN (strategy = 'jarvis' OR r_mult IS NULL) AND risk_usd > 0"
            " AND $4::numeric IS NOT NULL THEN round($4::numeric / risk_usd, 3) ELSE r_mult END"
            " WHERE id = $1",
            t["id"],
            price,
            result,
            pnl,
            fees,
            note,
        )
        out = {"id": t["id"], "result": result, "pnl": pnl}
        t = await shown(self.pool, t)  # the message: a paper trade at the size the app shows
        pnl, fees = t["pnl_usd"], t["fees_usd"]
        label = {
            "tp": "take-profit",
            "sl": "stop-loss",
            "trail": "trailing stop",
            "closed": "closed",
            "refused": "refused by Risk / exchange",
            "cancelled": "limit not filled, cancelled",
        }[result]
        await self.bus.publish_json(
            ALERTS,
            "bot.close",
            {
                "severity": "important",
                "agent": f"bot:{t['id']}:close",
                "title": f"{'PAPER ' if t['mode'] == 'paper' else 'LIVE '}{t['symbol']} {label}"
                + f" · {strategy_name(t.get('strategy'))}"
                + (f": {'+' if pnl >= 0 else '-'}${abs(pnl):.2f}" if pnl is not None else "")
                + (
                    f" ({inr(pnl, rate, signed=True)})"
                    if pnl is not None and (rate := await usd_inr(self.pool))
                    else ""
                ),
                "pnl": str(pnl) if pnl is not None else None,
                "exit": str(price) if price else None,
                "fees": f"${fees:.2f}" if fees is not None else None,
                "note": note,
                # the table on the card
                "strategy": t.get("strategy") or "pullback",
                "strategy_name": strategy_name(t.get("strategy")),
                "mode": t["mode"],
                "symbol": t["symbol"],
                "side": t["side"],
                "size": t["size"],
                "entry": str(t["entry"]),
                "stop_loss": str(t["stop_loss"]) if t.get("stop_loss") is not None else None,
                "take_profit": (
                    str(t["take_profit"]) if t.get("take_profit") is not None else None
                ),
                "result": label,
                "opened_at": t["opened_at"].isoformat() if t.get("opened_at") else None,
                "usd_inr": str(rate) if (rate := await usd_inr(self.pool)) else None,
            },
        )
        return out

    async def status(self) -> dict[str, Any]:
        cfg = await self.config()
        out: dict[str, Any] = {"config": cfg}
        for mode in ("paper", "live"):
            n, pnl = await self._today(mode)
            tot = await self.pool.fetchrow(
                "SELECT count(*) AS n, coalesce(sum(pnl_usd), 0) AS pnl,"
                " count(*) FILTER (WHERE pnl_usd > 0) AS wins FROM bot_trades_shown"
                " WHERE mode = $1 AND closed_at IS NOT NULL AND NOT (strategy LIKE ANY($2::text[]))"
                " AND result NOT IN ('refused', 'cancelled')",
                mode,
                NOT_BOT,
            )
            out[mode] = {
                "today": n,
                "today_pnl": pnl,
                "closed": int(tot["n"]),
                "wins": int(tot["wins"]),
                "total_pnl": D(tot["pnl"]),
            }
        out["by_strategy"] = {
            r["strategy"]: {
                "closed": int(r["n"]),
                "wins": int(r["wins"]),
                "total_pnl": D(r["pnl"]),
                "open": int(r["open"]),
            }
            for r in await self.pool.fetch(
                "SELECT strategy,"
                " count(*) FILTER (WHERE closed_at IS NOT NULL"
                " AND result NOT IN ('refused', 'cancelled')) AS n,"
                " count(*) FILTER (WHERE pnl_usd > 0) AS wins,"
                " coalesce(sum(pnl_usd), 0) AS pnl,"
                " count(*) FILTER (WHERE closed_at IS NULL) AS open"
                " FROM bot_trades_shown WHERE mode = 'paper' GROUP BY strategy"
            )
        }
        out["open"] = [
            dict(r)
            for r in await self.pool.fetch(
                "SELECT * FROM bot_trades_shown WHERE closed_at IS NULL"
                " AND NOT (strategy LIKE ANY($1::text[])) ORDER BY opened_at",
                NOT_BOT,
            )
        ]
        return out


async def shown(pool: Any, t: Any) -> Any:
    """The trade as every screen shows it: paper at its symbol's fixed size, live as it is
    (migration 0080). Only for display: what decides reads bot_trades."""
    return await pool.fetchrow("SELECT * FROM bot_trades_shown WHERE id = $1", t["id"]) or t


async def open_paper_trade(
    pool: Any,
    bus: RedisBus,
    strategy: str,
    symbol: str,
    side: str,
    size: int,
    entry: D,
    stop: D,
    target: D,
    ref: str,
    trail: dict[str, Any] | None = None,
    *,
    entry_kind: str = "market",
    filled: bool = True,
    expires_at: datetime | None = None,
    runner_managed: bool = False,
    mode: str = "paper",
) -> dict[str, Any] | None:
    """Record a simulated (paper) trade for a strategy: no order is sent. The setups agent's
    bot closes it at the stop-loss or take-profit from 1m candles, with fees. A stop or target
    on the wrong side of the entry (or on it) is refused: its result would mean nothing."""
    bad = bad_levels(side, entry, stop, target)
    if bad:
        log.error("trade not recorded: bad levels", extra={"strategy": strategy, "why": bad})
        return None
    cv = await pool.fetchval("SELECT contract_value FROM products WHERE symbol = $1", symbol)
    risk = (abs(entry - stop) * size * (D(cv) if cv else D(1))).quantize(D("0.01"))
    row = await pool.fetchrow(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, filled_at, trail, entry_kind, expires_at,"
        " runner_managed)"
        " VALUES ($15,$1,$2,$3,$4,$5,$6,$7,$8,$9, CASE WHEN $11 THEN now() END,"
        " $10::jsonb, $12, $13, $14)"
        " ON CONFLICT DO NOTHING RETURNING *",
        strategy,
        symbol,
        side,
        size,
        entry,
        stop,
        target,
        risk,
        ref,
        jsonx.dumps(trail).decode() if trail else None,
        filled,
        entry_kind,
        expires_at,
        runner_managed,
        mode,
    )
    if row is None:
        return None  # this strategy already has an open paper trade on that symbol
    seen = await shown(pool, row)
    await bus.publish_json(
        ALERTS,
        "bot.open",
        {
            "severity": "important",
            "agent": f"bot:{row['id']}",
            "title": f"{mode.upper()} {'LONG' if side == 'buy' else 'SHORT'} {seen['size']}"
            f" {symbol} {'limit ' if not filled else ''}@ {entry} · {strategy_name(strategy)}",
            "side": side,
            "mode": mode,
            "stop_loss": str(stop),
            "take_profit": str(target),
            "risk": f"${seen['risk_usd']:.2f}",
            "strategy_name": strategy_name(strategy),
            "strategy": strategy,
            "trade_id": row["id"],
            "symbol": symbol,
            "size": seen["size"],
            "entry": str(entry),
        },
    )
    return dict(row)
