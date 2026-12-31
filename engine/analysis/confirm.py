"""The confirmation test: STRONG, but only once closed 7m candles agree (owner, 2026-12-31).

A second signal beside the STRONG alerts, which stay as they are:
- WATCH: a STRONG signal comes. Its price and stop are kept; no trade.
- BUY: a closed 7m candle ends above that price with EMA 13 > 20 > 50 > 150, the 50 rising and
  RSI 14 over the level (60). SELL is the mirror image, with RSI under 100 minus the level.
- CANCELLED: the signal's stop trades first, or `candles` (30) closed candles pass.
- The stop stays the signal's own (owner's choice after the backtest: a stop at the low since the
  signal was hit by normal noise); the exit is STRONG's.

PAPER ONLY. It has its own tables, and no bot, order, risk check or kill switch reads it. A
confirmed BUY or SELL and its end go to the chart, the phone and Mattermost, named a paper test
(docs/strategies/confirm_signal.md: about as good as STRONG, not proven better). Only closed candles
count, and a decision once made is stored and never worked out again, so nothing repaints."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.analysis import verdict
from engine.common.trading.livepnl import NAMES
from engine.common.trading.products import product_info
from engine.common.trading.streams import ALERTS
from engine.strategies.ta import Bar, bucket_start, change, ema, resample, rma

log = logging.getLogger(__name__)

MINUTES = 7
EMAS = (13, 20, 50, 150)
RSI_N = 14
SOURCE = "signal.confirm"
WARMUP = timedelta(days=5)  # over 1,000 candles of 7m before the signal
FRESH_S = 1800  # older than this is not picked up or sent any more (after a long stop)
SHOW = timedelta(hours=4)  # a finished one stays in the top box this long
DAYS = 60  # and on the chart


@dataclass(frozen=True)
class Decision:
    state: str  # watch | open | cancelled
    seen: int  # closed candles so far
    at: int | None = None
    entry: float | None = None
    stop: float | None = None
    note: str = ""


def closed(m1: list[Bar], now: int) -> tuple[list[Bar], list[tuple[int, Bar]]]:
    """(the finished 1m candles, the finished 7m candles with the second they closed)."""
    done = [b for b in m1 if b.time + 60 <= now]
    if not done:
        return [], []
    end = done[-1].time + 60
    out = []
    for b in resample(done, MINUTES):
        # the day's last candle is shorter: the grid starts again at 00:00 UTC
        shut = min(b.time + MINUTES * 60, bucket_start(b.time, 1440) + 86400)
        if shut <= end:
            out.append((shut, b))
    return done, out


def rsi(close: list[float]) -> list[float]:
    ch = change(close)
    up = rma([x if x != x else max(x, 0.0) for x in ch], RSI_N)
    down = rma([x if x != x else max(-x, 0.0) for x in ch], RSI_N)
    return [u if u != u else 100.0 if d == 0 else 100 - 100 / (1 + u / d)
            for u, d in zip(up, down, strict=True)]  # fmt: skip


def decide(side: str, price: float, stop: float, since: int, level: float, limit: int,
           m1: list[Bar], now: int) -> Decision:  # fmt: skip
    """Where one WATCH stands. Pure: 1m candles in, the same answer every time."""
    d = 1 if side == "buy" else -1
    done, bars = closed(m1, now)
    after = [b for b in done if b.time >= since]
    broke = next((b.time for b in after if (b.low <= stop if d > 0 else b.high >= stop)), None)
    close = [b.close for _, b in bars]
    lines = [ema(close, n) for n in EMAS]
    strength = rsi(close)
    seen = 0
    for i, (shut, b) in enumerate(bars):
        if shut <= since:
            continue
        if seen >= limit or (broke is not None and broke < shut):
            break
        seen += 1
        fast = [x[i] * d for x in lines]
        slope = (lines[2][i] - lines[2][i - 1]) * d if i else 0.0
        strong = strength[i] > level if d > 0 else strength[i] < 100 - level
        if (b.close - price) * d > 0 and strong and slope > 0 and (
            fast[0] > fast[1] > fast[2] > fast[3]
        ):  # fmt: skip
            return Decision("open", seen, shut, b.close, stop, f"confirmed on candle {seen}")
    if broke is not None and seen < limit:
        return Decision("cancelled", seen, broke, note="its stop was hit first")
    if seen >= limit:
        end = [s for s, _ in bars if s > since][limit - 1]
        return Decision("cancelled", seen, end, note=f"no confirmation in {limit} candles")
    return Decision("watch", seen)


async def settings(pool: Any) -> dict[str, Any]:
    r = await pool.fetchrow("SELECT rsi, candles FROM confirm_settings WHERE id = 1")
    return {"rsi": float(r["rsi"]), "candles": int(r["candles"])}


async def set_settings(pool: Any, rsi_level: float, candles: int, actor: str) -> None:
    """For the next WATCH; one that runs keeps the values it started with."""
    await pool.execute(
        "UPDATE confirm_settings SET rsi = $1, candles = $2, changed_at = now(), changed_by = $3"
        " WHERE id = 1",
        rsi_level, candles, actor,
    )  # fmt: skip


async def _start(pool: Any, now: datetime) -> None:
    s = await settings(pool)
    for c in await pool.fetch(
        "SELECT id, symbol, idea_side, created_at, entry, stop, exits FROM market_calls m"
        " WHERE source = 'signal.strong' AND confidence = 'high' AND exits IS NOT NULL"
        " AND coalesce(review, '') NOT LIKE 'hold:%' AND created_at > $1 AND created_at <= $2"
        " AND NOT EXISTS (SELECT 1 FROM confirm_watches w WHERE w.call_id = m.id)"
        " ORDER BY created_at",
        now - timedelta(seconds=FRESH_S), now,
    ):  # fmt: skip
        ex = json.loads(c["exits"]) if isinstance(c["exits"], str) else c["exits"]
        # one at a time per symbol, as in the backtest
        await pool.execute(
            "INSERT INTO confirm_watches (call_id, symbol, side, since, price, stop, atr, rsi,"
            " candles) SELECT $1, $2, $3, $4, $5, $6, $7, $8, $9 WHERE NOT EXISTS (SELECT 1 FROM"
            " confirm_watches WHERE symbol = $2 AND state IN ('watch', 'open'))"
            " ON CONFLICT (call_id) DO NOTHING",
            c["id"], c["symbol"], c["idea_side"], c["created_at"], float(c["entry"]),
            float(ex.get("stop0") or c["stop"]), float(ex["atr"]), s["rsi"], s["candles"],
        )  # fmt: skip


async def _look(pool: Any, bus: Any, w: Any, now: datetime) -> None:
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close FROM candles WHERE symbol = $1 AND resolution = '1m'"
        " AND NOT is_mark AND ts >= $2 AND ts < $3 ORDER BY ts",
        w["symbol"], w["since"] - WARMUP, now,
    )  # fmt: skip
    m1 = [
        Bar(
            int(r["ts"].timestamp()),
            float(r["open"]),
            float(r["high"]),
            float(r["low"]),
            float(r["close"]),
            0.0,
        )
        for r in rows
    ]
    x = decide(w["side"], w["price"], w["stop"], int(w["since"].timestamp()), w["rsi"],
               w["candles"], m1, int(now.timestamp()))  # fmt: skip
    at = None if x.at is None else datetime.fromtimestamp(x.at, UTC)
    await pool.execute(
        "UPDATE confirm_watches SET state = $2, seen = $3, decided_at = $4, entry = $5,"
        " new_stop = $6, note = $7 WHERE id = $1 AND state = 'watch'",
        w["id"], x.state, x.seen, at, x.entry, x.stop, x.note,
    )  # fmt: skip
    if x.state != "open" or x.at is None or now.timestamp() - x.at > FRESH_S:
        return
    try:
        await _say(pool, bus, w, x)
    except Exception:  # not sent: the next round decides the same and tries again
        await pool.execute("UPDATE confirm_watches SET state = 'watch' WHERE id = $1", w["id"])
        raise


async def _say(pool: Any, bus: Any, w: Any, x: Decision) -> None:
    """The confirmed BUY or SELL to the phone and Mattermost. An alert: it places nothing."""
    from engine.analysis import conviction as C
    from engine.analysis.secondchance import in_trade

    word = "BUY" if w["side"] == "buy" else "SELL"
    c = C.Conviction(w["symbol"], w["side"], C.STRONG, [], float(x.entry or 0), w["stop"], w["atr"])
    plan = C.exit_words(c, await C._cost(pool, c))
    why = (f"the STRONG {word} from {w['price']:,.1f} got a closed 7m candle beyond it, with the"
           f" averages in order and RSI {'over' if word == 'BUY' else 'under'}"
           f" {w['rsi'] if word == 'BUY' else 100 - w['rsi']:g}")  # fmt: skip
    v = {"call": word, "idea_side": w["side"], "confidence": "high", "why": "", "frames": []}
    aid = f"confirm:{w['symbol']}:{int(w['since'].timestamp())}"
    await bus.publish_json(ALERTS, SOURCE, {
        "severity": "important", "agent": aid, "id": aid, "verdict": v,
        "title": f"CONFIRMED {word} {NAMES.get(w['symbol'], w['symbol'])} at {c.entry:,.1f}",
        "symbol": w["symbol"], "side": w["side"], "entry": c.entry, "stop": c.stop,
        "risk_points": abs(c.entry - c.stop), "why": why, "exit_plan": plan,
        "trail_from": C.trail_from(c), "already": await in_trade(pool, w["symbol"]),
        "verdict_card": f":test_tube: **Paper test:** {why}.\n\n:door: **Exit:** {plan}",
    })  # fmt: skip


async def _finish(pool: Any, bus: Any, w: Any, now: datetime) -> None:
    """The paper result: STRONG's own exit from the new entry and stop."""
    from engine.agents.setups.bot import far_target, paper_exit_trail
    from engine.analysis.conviction import TRAIL_AFTER_R, TRAIL_ATR
    from engine.analysis.marketjournal import _bars

    end = w["decided_at"] + timedelta(days=verdict.TRAIL_DAYS)
    bars = await _bars(pool, w["symbol"], w["decided_at"], min(now, end))
    if not bars:
        return
    ex = {"stop0": str(w["new_stop"]), "atr": str(w["atr"]), "mult": TRAIL_ATR,
          "after_r": TRAIL_AFTER_R, "be_r": 0}  # fmt: skip
    how, px, note = verdict.judge_trail(w["side"], w["entry"], ex, bars)
    if how == "time" and now < end:  # still running: where its stop is now
        pairs = [(Decimal(str(b["high"])), Decimal(str(b["low"]))) for b in bars]
        e = Decimal(str(w["entry"]))
        at = paper_exit_trail(w["side"], e, far_target(w["side"], e), ex, pairs)[2]
        await pool.execute(
            "UPDATE confirm_watches SET stop_now = $2 WHERE id = $1", w["id"], round(float(at), 1)
        )
        return
    fee = (await product_info(pool, w["symbol"]))["taker"]
    r = verdict.after_fees(w["side"], w["entry"], w["new_stop"], px, fee, fee)
    await pool.execute(
        "UPDATE confirm_watches SET state = 'closed', closed_at = $2, r = $3, note = $4, exit = $5"
        " WHERE id = $1 AND state = 'open'",
        w["id"], now, r, note, round(px, 1),
    )  # fmt: skip
    word, name = "BUY" if w["side"] == "buy" else "SELL", NAMES.get(w["symbol"], w["symbol"])
    aid = f"confirm:{w['symbol']}:{int(w['since'].timestamp())}"
    try:
        await bus.publish_json(ALERTS, "signal.result", {
            "severity": "important", "agent": aid, "id": f"result:{SOURCE}:{aid}",
            "title": f"{'✅' if r > 0 else '❌'} ENDED · CONFIRMED {word} {name} from"
                     f" {w['entry']:,.1f}: out at {px:,.1f} ({r:+.1f}R)",
            "symbol": w["symbol"], "side": w["side"], "result": "passed" if r > 0 else "failed",
            "reason": f"{note}. If you took it and are still in, the plan says it is over.",
            "alert_title": f"CONFIRMED {word} {name} at {w['entry']:,.1f} (paper test)",
        })  # fmt: skip
    except Exception:
        await pool.execute("UPDATE confirm_watches SET state = 'open' WHERE id = $1", w["id"])
        raise


async def check(pool: Any, bus: Any, now: datetime | None = None) -> None:
    """Once a minute: new WATCHes, then where each one stands. Writes only its own tables and
    sends alerts; it never trades."""
    now = now or datetime.now(UTC)
    await _start(pool, now)
    for state, step in (("watch", _look), ("open", _finish)):
        for w in await pool.fetch("SELECT * FROM confirm_watches WHERE state = $1", state):
            try:
                await step(pool, bus, w, now)
            except Exception:
                log.exception("confirmation test failed: %s", w["symbol"])


def _row(w: Any) -> dict[str, Any]:
    def at(k: str) -> int | None:
        return None if w[k] is None else int(w[k].timestamp())

    return {
        "side": w["side"], "state": w["state"], "time": at("since"), "price": w["price"],
        "stop": w["stop"], "seen": w["seen"], "candles": w["candles"], "entry": w["entry"],
        "stop_now": w["new_stop"] if w["stop_now"] is None else w["stop_now"],
        "decided": at("decided_at"), "closed": at("closed_at"), "exit": w["exit"], "r": w["r"],
        "note": w["note"],
    }  # fmt: skip


async def board(pool: Any, symbol: str, now: datetime | None = None) -> dict[str, Any]:
    """The newest one for the chart, the settings, and both signals' results side by side."""
    now = now or datetime.now(UTC)
    w = await pool.fetchrow(
        "SELECT * FROM confirm_watches WHERE symbol = $1 AND (state IN ('watch', 'open')"
        " OR coalesce(closed_at, decided_at) > $2) ORDER BY since DESC LIMIT 1",
        symbol, now - SHOW,
    )  # fmt: skip
    past = await pool.fetch(
        "SELECT * FROM confirm_watches WHERE symbol = $1 AND since > $2 ORDER BY since",
        symbol, now - timedelta(days=DAYS),
    )  # fmt: skip
    rec = await pool.fetchrow(
        "SELECT count(*) AS watched, count(*) FILTER (WHERE w.state = 'cancelled') AS cancelled,"
        " count(w.r) AS closed, coalesce(sum(w.r), 0) AS r, count(m.r) AS strong_closed,"
        " coalesce(sum(m.r), 0) AS strong_r FROM confirm_watches w"
        " LEFT JOIN market_calls m ON m.id = w.call_id WHERE w.symbol = $1",
        symbol,
    )
    return {
        "symbol": symbol,
        "settings": await settings(pool),
        "watch": w and _row(w),
        "signals": [_row(x) for x in past],
        "record": {k: round(float(v), 2) if k in ("r", "strong_r") else int(v)
                   for k, v in dict(rec).items()},
    }  # fmt: skip


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    s, w, r = b["settings"], b["watch"], b["record"]
    if w is None:
        now = "nothing is watched"
    else:
        word = "BUY" if w["side"] == "buy" else "SELL"
        now = {
            "watch": f"watching {w['price']:,.1f} for a {word}, {w['seen']} of {w['candles']}"
                     f" candles, cancelled if {w['stop']:,.1f} trades",
            "open": f"{word} confirmed at {w['entry'] or 0:,.1f}, stop now"
                    f" {w['stop_now'] or 0:,.1f}",
            "cancelled": f"the {word} from {w['price']:,.1f} was cancelled: {w['note']}",
            "closed": f"the {word} ended at {w['r'] or 0:+.2f}R",
        }[w["state"]]  # fmt: skip
    return (f"Confirmation test on {b['symbol']} (a paper test: alerts, no orders): {now}."
            f" RSI level {s['rsi']:g}, at most {s['candles']} closed 7m candles. So far"
            f" {r['watched']} STRONG signals watched, {r['cancelled']} cancelled, {r['closed']}"
            f" finished for {r['r']:+.1f}R; the same STRONG signals without it:"
            f" {r['strong_closed']} finished for {r['strong_r']:+.1f}R. On old prices it did about"
            " as well as STRONG; not proven better.")  # fmt: skip
