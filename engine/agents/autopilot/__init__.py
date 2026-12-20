"""Autopilot agent: paper-trades BTCUSD and XAUTUSD by itself, one book per symbol.

Every closed 7m candle, per book (autopilot_books, mode 'paper'):
  1. an open trade whose 4h trend has turned against it while losing is closed (invalidated);
  2. otherwise, with no open trade, the newest fresh idea (the setups agent's idea types:
     OB zone idea, retest, false break, confluence, FRVP POC, near miss, reversal) is taken
     if the playbook allows that type on this symbol, the session is open (gold) and the
     book's caps allow it (trades / day, daily loss in R, a losing streak pauses it);
  3. SL / TP are designed by engine/autopilot/policy.py from the symbol's profile.
Every 30 s, open trades are run on closed 1m candles (break-even, trailing, time stop) and
closed with a reason; each trade's journal (why in, SL / TP design, events, why out, MFE /
MAE, R after fees) is in bot_trades. Every night the review (engine/autopilot/review.py)
re-learns the playbook and the exits and checks readiness for live.

PAPER ONLY: this agent holds no keys and sends no orders.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.agents.autopilot.live import LiveDesk
from engine.agents.setups.bot import open_paper_trade, trade_pnl
from engine.analysis.obsignals import has_mark, ob_signals
from engine.autopilot import levels as key_levels
from engine.autopilot import pullback
from engine.autopilot.data import product_info
from engine.autopilot.policy import (
    Live,
    against_trend,
    lesson,
    manage_bar,
    plan_trade,
    size_for,
    trend_reaction,
)
from engine.autopilot.profiles import COUNTER_SETUPS, PROFILES, SETUP_NAMES, SETUPS, Exits
from engine.autopilot.review import review, summary_line
from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.trading.entryguard import (
    LAB_AUTOPILOT,
    LAB_SETUP,
    lab_guard,
    log_block,
    side_guard,
)
from engine.common.trading.streams import ALERTS
from engine.common.trading.trail import candles, current_atr
from engine.strategies.data import load_1m

log = logging.getLogger("autopilot")
AGENT = "autopilot"
STRATEGY = "autopilot"
REVIEW_UTC = (18, 45)  # 00:15 IST
PAUSE_H = 12
EXIT_TEXT = {
    "tp": "take-profit hit",
    "sl": "stop-loss hit (the setup failed)",
    "be": "stopped at break-even (no loss)",
    "trail": "trailing stop hit (profit locked)",
    "time": "time stop: went nowhere",
    "invalidated": "cut: the 4h trend turned against a losing trade",
    "manual": "closed by hand",
}
RESULT = {"tp": "tp", "sl": "sl", "be": "trail", "trail": "trail"}  # else 'closed'


def session(ts: datetime) -> str:
    h = ts.astimezone(UTC).hour
    return "Asia" if h < 7 else "London" if h < 13 else "New York" if h < 21 else "late"


def with_trend(s: dict[str, Any]) -> bool:
    return s.get("trend") == ("up" if s.get("side") == "buy" else "down")


def pick_signal(signals: list[dict[str, Any]], now: float, minutes: int) -> dict[str, Any] | None:
    """The best fresh signal with an entry and a stop (two candles old at most): with the 4h
    trend first, then the newest."""
    fresh = [
        s
        for s in signals
        if s.get("status", "idea") in SETUPS and now - s["close_time"] <= 2 * minutes * 60
    ]
    return max(fresh, key=lambda s: (with_trend(s), s["time"])) if fresh else None


HIST_MIN = 20  # replayed trades before the history counts
SLIP_ATR = 0.15  # skip an entry this far (in ATR) from the signal's price: chasing


def history_says_no(setup: str, pb: Any, live: bool) -> str | None:
    """Why the past says not to take this setup now (None: go).
    - a counter-trend pullback needs a replay of the last 90 days that pays (20+ trades);
    - any setup whose replay clearly loses (30+ trades, < 0R a trade) is skipped;
    - on a LIVE book a setup still learning in paper (< 20 trades) needs a paying replay."""
    n = int(pb["hist_trades"] or 0) if pb else 0
    avg = float(pb["hist_avg_r"]) if pb and pb["hist_avg_r"] is not None else None
    pays = n >= HIST_MIN and avg is not None and avg > 0
    if setup == "countertrend" and not pays:
        if not n:
            return "counter-trend pullbacks wait for the nightly replay of past prices"
        return f"counter-trend pullbacks replayed {n} trades at {avg or 0:+.2f}R: not proven"
    if n >= 30 and avg is not None and avg < 0:
        return f"the replay of the last 90 days loses ({n} trades, {avg:+.2f}R a trade)"
    if live and (not pb or pb["state"] == "learning") and not pays:
        return "still learning in paper; live takes only setups that are proven"
    return None


def _j(v: Any) -> Any:
    return jsonx.loads(v) if isinstance(v, str | bytes) else v


class AutopilotAgent:
    def __init__(self, pool: Any, bus: RedisBus, every_s: float = 30) -> None:
        self.pool = pool
        self.bus = bus
        self.every_s = every_s
        self._stop = False
        self._bucket: dict[str, int] = {}
        self._reviewed: str = ""
        self.desk = LiveDesk(pool, bus)
        self._lv_try: dict[str, float] = {}  # last key-level rebuild attempt per symbol
        self._pb: dict[str, tuple[int, list[dict[str, Any]]]] = {}  # pullback signals cache
        self.stats: dict[str, int] = {"cycles": 0, "opened": 0, "closed": 0, "errors": 0}

    # ---- decisions log (why a trade was / was not taken), shown in the app
    async def note(self, sym: str, text: str, **extra: Any) -> None:
        key = f"{self.bus.prefix}autopilot:log:{sym}"
        item = jsonx.dumps({"ts": time.time(), "text": text, **extra}).decode()
        await self.bus.redis.lpush(key, item)
        await self.bus.redis.ltrim(key, 0, 29)

    async def books(self) -> list[dict[str, Any]]:
        return [dict(r) for r in await self.pool.fetch("SELECT * FROM autopilot_books")]

    async def open_trade(self, sym: str) -> Any:
        return await self.pool.fetchrow(
            "SELECT * FROM bot_trades WHERE strategy = $1 AND symbol = $2 AND closed_at IS NULL",
            STRATEGY,
            sym,
        )

    # ---- running open trades
    async def manage(self) -> list[dict[str, Any]]:
        closed = []
        for t in await self.pool.fetch(
            "SELECT * FROM bot_trades WHERE strategy = $1 AND mode = 'paper' AND closed_at IS NULL",
            STRATEGY,
        ):
            st = _j(t["trail"]) or {}
            live = Live.from_json(st)
            seen = int(st.get("seen") or live.opened)
            info = await product_info(self.pool, t["symbol"])
            hit = None
            n_events = len(live.events)
            for b in await candles(self.pool, t["symbol"], datetime.fromtimestamp(seen, UTC)):
                seen = b.time + 60
                hit = manage_bar(live, b.time, b.high, b.low, b.close, info["tick"])
                if hit:
                    break
            if hit:
                closed.append(await self.close(t, live, hit[0], hit[1], n_events))
            else:
                await self._save(t, live, seen, n_events)
        for t in await self.pool.fetch(
            "SELECT * FROM bot_trades WHERE strategy = $1 AND mode = 'live' AND closed_at IS NULL",
            STRATEGY,
        ):
            done = await self._manage_live(t)
            if done:
                closed.append(done)
        return closed

    async def _manage_live(self, t: Any) -> dict[str, Any] | None:
        """A live trade: the entry's fate, then the same break-even / trailing / time rules as
        paper, carried out on Delta through Risk -> Execution (live.py). The bracket stop and
        target close it on Delta; this records the close when the position is gone."""
        sym = t["symbol"]
        st = _j(t["trail"]) or {}
        live = Live.from_json(st)
        s = await self.desk.status(t)
        if s.state == "pending":
            return None
        if s.state == "refused":
            await self.pool.execute(
                "UPDATE bot_trades SET closed_at = now(), result = 'refused',"
                " exit_reason = 'refused', note = $2 WHERE id = $1",
                t["id"],
                s.reason,
            )
            await self.note(sym, f"live entry refused by Risk / Delta: {s.reason}", trade=t["id"])
            await self.bus.publish_json(
                ALERTS,
                "bot.refused",
                {"severity": "important", "agent": f"autopilot:{t['id']}:refused",
                 "title": f"AUTOPILOT LIVE {sym}: entry refused", "note": s.reason,
                 "symbol": sym},
            )  # fmt: skip
            return {"id": t["id"], "reason": "refused", "r": None}
        if t["filled_at"] is None and s.entry is not None:
            live.entry = live.best = live.worst = s.entry  # R from the real fill
            await self.pool.execute(
                "UPDATE bot_trades SET filled_at = now(), entry = $2 WHERE id = $1",
                t["id"],
                Decimal(str(s.entry)),
            )
            t = await self.pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
            await self.note(sym, f"live entry filled @ {s.entry:g}", trade=t["id"])
        if s.state == "flat":
            assert s.exit is not None
            reason = st.get("closing") or (
                "tp" if abs(s.exit - live.tp) < abs(s.exit - live.stop) else live.stop_reason()
            )
            return await self.close(t, live, reason, s.exit, len(live.events))
        seen = int(st.get("seen") or live.opened)
        n_events, old_stop = len(live.events), live.stop
        info = await product_info(self.pool, sym)
        closing = st.get("closing")
        if closing:  # asked to close, still open: a refused close is sent again
            await self.desk.retry_close(t)
        for b in await candles(self.pool, sym, datetime.fromtimestamp(seen, UTC)):
            seen = b.time + 60
            hit = manage_bar(live, b.time, b.high, b.low, b.close, info["tick"])
            if hit:
                if hit[0] == "time" and not closing:
                    closing = "time"
                    await self.desk.close(t, "time stop")
                break  # stop / target: Delta's bracket orders close it
        if live.stop != old_stop:
            await self.desk.move_stop(t, Decimal(str(live.stop)))
        await self._save(t, live, seen, n_events, closing=closing)
        return None

    async def _save(
        self, t: Any, live: Live, seen: int, n_events: int, closing: str | None = None
    ) -> None:
        new_events = live.events[n_events:]
        await self.pool.execute(
            "UPDATE bot_trades SET trail = $2::jsonb, stop_loss = $3, mfe_r = $4, mae_r = $5,"
            " events = events || $6::jsonb WHERE id = $1",
            t["id"],
            jsonx.dumps(
                {**live.to_json(), "seen": seen, **({"closing": closing} if closing else {})}
            ).decode(),
            Decimal(str(live.stop)),
            round(live.mfe_r, 3),
            round(live.mae_r, 3),
            jsonx.dumps(new_events).decode(),
        )
        for e in new_events:
            what = {
                "be": "stop moved to break-even",
                "trend": "4h trend turned against the trade: stop moved to lock profit",
            }.get(e["e"], "trailing stop moved")
            await self.note(t["symbol"], f"{what}: {e['stop']:g} (trade at +{e['r']}R)")

    async def close(
        self, t: Any, live: Live, reason: str, price: float, n_saved: int = 0
    ) -> dict[str, Any]:
        sym = t["symbol"]
        info = await product_info(self.pool, sym)
        result = RESULT.get(reason, "closed")
        pnl, fees = trade_pnl(
            t["side"], Decimal(str(t["entry"])), Decimal(str(price)), int(t["size"]),
            Decimal(str(info["cv"])), Decimal(str(info["maker"])), Decimal(str(info["taker"])),
            result,
        )  # fmt: skip
        risk = Decimal(str(t["risk_usd"])) or Decimal(1)
        r_mult = (pnl / risk).quantize(Decimal("0.001"))
        ctx = _j(t.get("context")) or {}
        held_h = (time.time() - live.opened) / 3600
        learn = lesson(reason, float(r_mult), live.mfe_r, live.mae_r,
                       str(ctx.get("setup_name") or ""), ctx.get("trend_4h"), held_h)  # fmt: skip
        await self.pool.execute(
            "UPDATE bot_trades SET closed_at = now(), exit_price = $2, result = $3, pnl_usd = $4,"
            " fees_usd = $5, exit_reason = $6, r_mult = $7, mfe_r = $8, mae_r = $9,"
            " stop_loss = $10, note = $11, events = events || $12::jsonb, lesson = $13"
            " WHERE id = $1",
            t["id"], Decimal(str(price)), result, pnl, fees, reason, r_mult,
            round(live.mfe_r, 3), round(live.mae_r, 3), Decimal(str(live.stop)),
            EXIT_TEXT.get(reason, reason), jsonx.dumps(live.events[n_saved:]).decode(), learn,
        )  # fmt: skip
        self.stats["closed"] += 1
        why = EXIT_TEXT.get(reason, reason)
        await self.note(sym, f"closed: {why}, {r_mult:+}R (${pnl:+.2f}). {learn}", trade=t["id"])
        await self.bus.publish_json(
            ALERTS,
            "bot.close",
            {
                "severity": "info",
                "agent": f"autopilot:{t['id']}:close",
                "title": f"AUTOPILOT {str(t['mode']).upper()} {sym} {why}: {r_mult:+}R"
                f" ({'+' if pnl >= 0 else '-'}${abs(pnl):.2f})",
                "strategy": STRATEGY,
                "strategy_name": "Autopilot",
                "mode": t["mode"],
                "symbol": sym,
                "side": t["side"],
                "size": t["size"],
                "entry": str(t["entry"]),
                "exit": str(price),
                "result": why,
                "note": f"{learn} (best +{live.mfe_r:.2f}R, worst -{live.mae_r:.2f}R)",
                "pnl": str(pnl),
            },
        )
        await self._streak(sym)
        return {"id": t["id"], "reason": reason, "r": float(r_mult)}

    async def _streak(self, sym: str) -> None:
        book = await self.pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = $1", sym)
        n = int(book["loss_streak"]) if book else 4
        rs = [
            r["r_mult"]
            for r in await self.pool.fetch(
                "SELECT r_mult FROM bot_trades WHERE strategy = $1 AND symbol = $2"
                " AND r_mult IS NOT NULL ORDER BY closed_at DESC LIMIT $3",
                STRATEGY,
                sym,
                n,
            )
        ]
        if len(rs) == n and all(r < 0 for r in rs):
            until = datetime.now(UTC) + timedelta(hours=PAUSE_H)
            why = f"{n} losses in a row: paused {PAUSE_H} h to let the market settle"
            await self.pool.execute(
                "UPDATE autopilot_books SET paused_until = $2, pause_reason = $3,"
                " updated_by = 'autopilot', updated_at = now() WHERE symbol = $1",
                sym,
                until,
                why,
            )
            await self.note(sym, why)
            if book and book["mode"] == "live":  # a live book that keeps losing goes back to paper
                await self.pool.execute(
                    "UPDATE autopilot_books SET mode = 'paper', updated_by = 'autopilot',"
                    " updated_at = now() WHERE symbol = $1",
                    sym,
                )
                text = f"{sym} LIVE turned off: {n} losses in a row; back to paper"
                await self.note(sym, text)
                await self.bus.publish_json(
                    ALERTS,
                    "autopilot.demote",
                    {"severity": "critical", "agent": f"autopilot:demote:{sym}",
                     "title": f"AUTOPILOT {text}",
                     "note": "Turn live back on in Bot -> Autopilot (needs your code)."},
                )  # fmt: skip

    # ---- taking trades
    async def today(self, sym: str) -> tuple[int, float]:
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        r = await self.pool.fetchrow(
            "SELECT count(*) AS n, coalesce(sum(r_mult), 0) AS r FROM bot_trades"
            " WHERE strategy = $1 AND symbol = $2 AND opened_at >= $3"
            " AND result IS DISTINCT FROM 'refused'",
            STRATEGY,
            sym,
            start,
        )
        return int(r["n"]), float(r["r"])

    async def blocked(self, book: dict[str, Any], now: datetime) -> str | None:
        """Why the book takes no new trade now, else None."""
        prof = PROFILES[book["symbol"]]
        if book["mode"] not in ("paper", "live"):
            return "book is off"
        if book.get("paused_until") and book["paused_until"] > now:
            return f"paused: {book.get('pause_reason') or 'by the owner'}"
        if why := prof.closed(now):
            return why
        n, r = await self.today(book["symbol"])
        if n >= int(book["max_trades_day"]):
            return f"{n} trades today (cap {book['max_trades_day']})"
        if r <= -float(book["daily_loss_r"]):
            return f"daily loss reached ({r:+.1f}R, cap -{book['daily_loss_r']}R): done for today"
        return None

    async def pullbacks(
        self, sym: str, trend: str | None, exits: Exits, now_s: float
    ) -> list[dict[str, Any]]:
        """Pullback signals (with the trend at a key level; against it through one) on the last
        closed 15m candles. Key levels rebuilt once a day if the nightly review has not."""
        if trend not in ("up", "down"):
            return []
        age = await key_levels.age_h(self.pool, sym)
        if (age is None or age > 26) and now_s - self._lv_try.get(sym, 0) > 6 * 3600:
            self._lv_try[sym] = now_s
            await key_levels.rebuild(self.pool, sym)
        bucket = int(now_s) // (pullback.TF * 60)
        hit = self._pb.get(sym)
        if hit and hit[0] == bucket:
            return hit[1]
        now = datetime.fromtimestamp(now_s, UTC)
        one = await load_1m(
            self.pool, sym, now - timedelta(days=2), mark=await has_mark(self.pool, sym)
        )
        one = [b for b in one if b.time + 60 <= now_s]
        out = (
            pullback.signals_now(one, trend, await key_levels.load(self.pool, sym), exits.tp_r)
            if len(one) > 600
            else []
        )
        self._pb[sym] = (bucket, out)
        return out

    async def consider(self, book: dict[str, Any], now_s: float | None = None) -> str:
        """One decision for one book on a closed 7m candle; returns what happened."""
        sym = book["symbol"]
        prof = PROFILES[sym]
        now_s = now_s or time.time()
        now = datetime.fromtimestamp(now_s, UTC)
        res = await ob_signals(self.pool, sym, prof.signal_minutes, days=0.25, now=now_s)
        trend = res.get("trend")
        await self._trend_watch(sym, trend)
        t = await self.open_trade(sym)
        if t is not None:
            return await self._react(t, trend)
        why = await self.blocked(book, now)
        if why:
            return f"no new trade: {why}"
        exits = Exits.from_dict(_j(book.get("exits")), prof.exits)
        extra = await self.pullbacks(sym, trend, exits, now_s)
        s = pick_signal([*(res.get("signals") or []), *extra], now_s, prof.signal_minutes)
        if s is None:
            return "no fresh setup"
        setup = s.get("status", "idea")
        name = SETUP_NAMES.get(setup, setup)
        if setup in COUNTER_SETUPS:  # against the trend by design: the evidence decides
            if setup == "countertrend" and trend not in ("up", "down"):
                return "no fresh setup"
        else:
            if trend not in ("up", "down"):
                msg = f"skipped {name}: no clear 4h trend"
                await self.note(sym, msg)
                return msg
            if against_trend(s["side"], trend):
                msg = f"skipped {name} {s['side'].upper()}: against the 4h {trend} trend"
                await self.note(sym, msg)
                return msg
        ref = f"{STRATEGY}:{sym}:{s['time']}"
        if await self.pool.fetchval("SELECT 1 FROM bot_trades WHERE setup_id = $1", ref):
            return "setup already taken"
        pb = await self.pool.fetchrow(
            "SELECT state, reason, hist_trades, hist_avg_r, hold_until, hold_reason"
            " FROM autopilot_playbook WHERE symbol = $1 AND setup = $2",
            sym,
            setup,
        )
        if pb and pb["hold_until"] is not None and pb["hold_until"] > now:
            msg = f"skipped {SETUP_NAMES.get(setup, setup)}: held off ({pb['hold_reason']})"
            await self.note(sym, msg)
            return msg
        if pb and pb["state"] == "off":
            msg = f"skipped {SETUP_NAMES.get(setup, setup)}: {pb['reason']}"
            await self.note(sym, msg)
            return msg
        nope = history_says_no(setup, pb, book["mode"] == "live")
        if nope:
            msg = f"skipped {name}: {nope}"
            await self.note(sym, msg)
            return msg
        bars = await candles(self.pool, sym, now - timedelta(minutes=5))
        if not bars:
            return "no price"
        price = bars[-1].close
        atr_d = await current_atr(self.pool, sym, prof.atr_minutes)
        atr = float(atr_d) if atr_d else None
        guard = await side_guard(self.pool, sym, s["side"], now)
        if not guard and setup in LAB_SETUP:  # the backtest lab proved this setup loses here
            key = LAB_SETUP[setup]
            guard = await lab_guard(self.pool, key, sym, now, autopilot=key in LAB_AUTOPILOT)
        if guard:
            e, st = float(s["entry"]), float(s["stop"])
            mode = "live" if book["mode"] == "live" else "paper"
            await log_block(self.pool, STRATEGY, mode, sym, s["side"], guard,
                            (e, st, e + 2 * (e - st)), now)  # fmt: skip
            msg = f"skipped {name} {s['side'].upper()}: {guard}"
            await self.note(sym, msg)
            return msg
        slip = abs(price - float(s["entry"]))
        if atr and slip > SLIP_ATR * atr:  # the move left without us: don't chase it
            msg = (
                f"skipped {name} {s['side'].upper()}: price {price:g} is {slip:g} from the"
                f" signal's {float(s['entry']):g} (over {SLIP_ATR:g} ATR {atr:g}: chasing)"
            )
            await self.note(sym, msg)
            return msg
        if s.get("tp_r"):  # a counter-trend pullback aims at the next level, not the full target
            exits = Exits.from_dict({"tp_r": float(s["tp_r"])}, exits)
        info = await product_info(self.pool, sym)
        plan, pwhy = plan_trade(prof, exits, s["side"], price, float(s["stop"]), atr, info["tick"])
        if plan is None:
            msg = f"skipped {name} {s['side'].upper()}: {pwhy}"
            await self.note(sym, msg)
            return msg
        size = size_for(float(book["risk_usd"]), plan["risk_pts"], info["cv"])
        if size < 1:
            msg = f"skipped {name}: one contract risks more than ${book['risk_usd']}"
            await self.note(sym, msg)
            return msg
        context = {
            "setup": setup,
            "setup_name": name,
            "signal_why": s.get("why"),
            "score": s.get("score"),
            "trend_4h": s.get("trend") or res.get("trend"),
            "signal_entry": s["entry"],
            "slippage_pts": round(abs(price - float(s["entry"])), 6),
            "atr": atr,
            "atr_pct": round(atr / price * 100, 3) if atr else None,
            "session": session(now),
            "weekday": now.strftime("%a"),
            "playbook": pb["state"] if pb else "learning",
            "value_area": res.get("value_area"),
            "level": s.get("level"),
            "pullback": {"depth_atr": s.get("depth_atr"), "retrace_pct": s.get("retrace_pct")}
            if setup in ("pullback", "countertrend")
            else None,
        }
        live = Live(s["side"], price, plan["stop"], plan["stop"], plan["tp"], atr or 0.0,
                    int(now_s) // 60 * 60, exits)  # fmt: skip
        state = {**live.to_json(), "seen": int(now_s) // 60 * 60}
        is_live = book["mode"] == "live"
        if is_live:
            nope = await self.desk.why_not(sym)
            if nope:
                msg = f"skipped {name} (live): {nope}"
                await self.note(sym, msg)
                return msg
            risk = (Decimal(str(plan["risk_pts"])) * size * Decimal(str(info["cv"]))).quantize(
                Decimal("0.01")
            )
            row = await self.desk.open(
                sym, s["side"], size, Decimal(str(price)), Decimal(str(plan["stop"])),
                Decimal(str(plan["tp"])), ref, risk, jsonx.dumps(state).decode(),
            )  # fmt: skip
        else:
            row = await open_paper_trade(
                self.pool, self.bus, STRATEGY, sym, s["side"], size, Decimal(str(price)),
                Decimal(str(plan["stop"])), Decimal(str(plan["tp"])), ref, state,
                runner_managed=True,
            )  # fmt: skip
        if row is None:
            return "a trade is already open"
        await self.pool.execute(
            "UPDATE bot_trades SET context = $2::jsonb, plan = $3::jsonb WHERE id = $1",
            row["id"],
            jsonx.dumps(context).decode(),
            jsonx.dumps(plan).decode(),
        )
        self.stats["opened"] += 1
        msg = (
            f"opened {'LIVE ' if is_live else ''}{s['side'].upper()} {size} @ {price:g}:"
            f" {name} ({context['trend_4h']} 4h"
            f" trend); stop {plan['stop']:g} ({plan['risk_units']:,g} {plan['unit']},"
            f" {plan['risk_pct']}%, {plan['stop_method']}), target {plan['tp']:g}"
            f" ({plan['tp_units']:,g} {plan['unit']}, {exits.tp_r:g}R)"
        )
        await self.note(sym, msg, trade=row["id"])
        return msg

    async def _trend_watch(self, sym: str, trend: str | None) -> None:
        """Note (and tell the owner) when a symbol's 4h trend changes."""
        key = f"{self.bus.prefix}autopilot:trend:{sym}"
        old = await self.bus.redis.get(key)
        old_s = old.decode() if isinstance(old, bytes) else old
        now = trend or "none"
        if old_s == now:
            return
        await self.bus.redis.set(key, now)
        if old_s is None:
            return  # first look after a start: nothing changed
        side = {"up": "longs only", "down": "shorts only"}.get(now, "no new trades")
        text = f"{sym} 4h trend turned {now} (was {old_s}): {side} from now"
        await self.note(sym, text)
        await self.bus.publish_json(
            ALERTS,
            "autopilot.trend",
            {"severity": "info", "agent": f"autopilot:trend:{sym}:{now}",
             "title": f"AUTOPILOT {text}", "symbol": sym, "trend": now},
        )  # fmt: skip

    async def _react(self, t: Any, trend: str | None) -> str:
        """An open trade when the 4h trend has turned against it: cut it while losing, lock
        at least half the gain while winning."""
        if not against_trend(t["side"], trend):
            return "trade open, with the trend"
        ctx = _j(t["context"]) or {}
        if ctx.get("setup") in COUNTER_SETUPS and ctx.get("trend_4h") == trend:
            return "counter-trend trade open: run by its stop and target"
        is_live = t["mode"] == "live"
        if is_live and t["filled_at"] is None:
            return "live entry not filled yet"
        st = _j(t["trail"]) or {}
        if st.get("closing"):
            return f"closing ({st['closing']})"
        live = Live.from_json(st)
        bars = await candles(self.pool, t["symbol"], datetime.now(UTC) - timedelta(minutes=5))
        if not bars:
            return "trade open (no price)"
        price = bars[-1].close
        info = await product_info(self.pool, t["symbol"])
        act = trend_reaction(live, price, trend, info["tick"])
        if act is None:
            return "trade open: the 4h trend turned, the stop already protects it"
        seen = int(st.get("seen") or live.opened)
        if act[0] == "close":
            if is_live:  # close on Delta; the close is recorded when the position is gone
                await self.desk.close(t, "the 4h trend turned against a losing trade")
                await self._save(t, live, seen, len(live.events), closing="invalidated")
                return "closing live: the 4h trend turned against a losing trade"
            await self.close(t, live, "invalidated", price)
            return "closed: the 4h trend turned against a losing trade"
        n = len(live.events)
        live.stop = float(act[1] or live.stop)
        live.events.append({"t": int(time.time()), "e": "trend", "stop": live.stop,
                            "r": round(live.r_at(price), 2)})  # fmt: skip
        if is_live:
            await self.desk.move_stop(t, Decimal(str(live.stop)))
        await self._save(t, live, seen, n)
        return f"4h trend turned: stop moved to {live.stop:g} to lock profit"

    # ---- the loop
    async def maybe_review(self, now: datetime) -> None:
        day = now.strftime("%Y-%m-%d")
        if self._reviewed == day or (now.hour, now.minute) < REVIEW_UTC:
            return
        self._reviewed = day
        lines = []
        for sym in PROFILES:
            rep = await review(self.pool, sym)
            lines.append(summary_line(rep))
        await self.bus.publish_json(
            ALERTS,
            "autopilot.review",
            {"severity": "info", "agent": f"autopilot:review:{day}",
             "title": "Autopilot nightly review (paper)", "body": "\n".join(lines)},
        )  # fmt: skip

    async def cycle(self, now_s: float | None = None) -> None:
        now_s = now_s or time.time()
        for c in await self.manage():
            log.info("autopilot trade closed", extra=c)
        for book in await self.books():
            sym = book["symbol"]
            prof = PROFILES.get(sym)
            if prof is None:
                continue
            bucket = int(now_s) // (prof.signal_minutes * 60)
            if self._bucket.get(sym) == bucket:
                continue
            self._bucket[sym] = bucket
            try:
                what = await self.consider(book, now_s)
                await self.bus.redis.set(
                    f"{self.bus.prefix}autopilot:last:{sym}",
                    jsonx.dumps({"ts": now_s, "text": what}).decode(),
                )
            except Exception:
                self.stats["errors"] += 1
                log.exception("autopilot decision failed", extra={"symbol": sym})

    async def run(self) -> None:
        while not self._stop:
            self.stats["cycles"] += 1
            try:
                await self.cycle()
                await self.maybe_review(datetime.now(UTC))
            except Exception:
                self.stats["errors"] += 1
                log.exception("autopilot cycle failed")
            await self.bus.heartbeat(
                AGENT, {"agent": AGENT, "ts": time.time(), **self.stats},
                ttl_s=int(self.every_s * 3),
            )  # fmt: skip
            await asyncio.sleep(self.every_s)

    def stop(self) -> None:
        self._stop = True
