"""The second chance: a new entry in the direction of a STRONG trade that already runs, for when the
owner missed the first one (owner, 2026-12-31).

The moment: the 1h trend was lost after the STRONG's entry (a dip) and is back on its side, the 4h
trend is still there, the 15m agrees, and at least 4 h passed.
Only the first such moment of each STRONG: later ones tested worse. It is a new trade with its own
stop and trail from the price then, never an add-on. Tested on old prices: about as good as the
STRONG itself, not proven (docs/strategies/strong_4h.md section 8).

It goes to the phone and Mattermost only when the owner is NOT in that symbol already: with a live
position, or an entry order waiting, it stays in the app (`in_trade`). It places nothing. Saved and
graded like every other call. The moment is worked out from closed candles each time, so a restart
neither repeats it nor sends an old one."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.analysis import alertlearn, strongsignals, verdict
from engine.analysis.trend import MIN_BARS
from engine.common.trading.livepnl import NAMES
from engine.strategies.ta import Bar, atr, ema

log = logging.getLogger(__name__)

SOURCE = "signal.again"
AFTER_S = 4 * 3600  # the first hours are the STRONG alert itself
FRESH_S = 30 * 60  # said within this of the moment, or not at all
SECONDS = {"15m": 900, "1h": 3600, "4h": 14400}
BARS = 1500  # 15m bars: over two weeks, longer than the first dip takes

Read = tuple[int, int, float]  # when the candle closed, its trend (+1 / 0 / -1), its close


def reads(bars: list[Any], seconds: int) -> list[Read]:
    """The trend at every candle's close: the report's rule (price, EMA 20, EMA 50 in order)."""
    c = [b.close for b in bars]
    fast, slow = ema(c, 20), ema(c, 50)
    return [
        (int(b.time) + seconds, 1 if x > f > s else -1 if x < f < s else 0, x)
        for i, (b, x, f, s) in enumerate(zip(bars, c, fast, slow, strict=True))
        if i >= MIN_BARS - 1
    ]


def moment(d: int, since: int, m15: list[Read], h1: list[Read],
           h4: list[Read]) -> tuple[int, float] | None:  # fmt: skip
    """(when, price) of the first second chance after `since`; d = +1 for a buy, -1 for a sell."""
    lost, i1, i4 = False, -1, -1
    for t, way, px in m15:
        while i1 + 1 < len(h1) and h1[i1 + 1][0] <= t:
            i1 += 1
        while i4 + 1 < len(h4) and h4[i4 + 1][0] <= t:
            i4 += 1
        if t <= since or i1 < 0 or i4 < 0:
            continue
        lost = lost or h1[i1][1] != d
        if lost and t >= since + AFTER_S and way == d and h1[i1][1] == d and h4[i4][1] == d:
            return t, px
    return None


async def _bars(pool: Any, symbol: str, tf: str, now: datetime, n: int) -> list[Any]:
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close FROM candles WHERE symbol = $1 AND resolution = $2"
        " AND NOT is_mark AND ts <= $3 ORDER BY ts DESC LIMIT $4",
        symbol, tf, now - timedelta(seconds=SECONDS[tf]), n,
    )  # fmt: skip
    return [
        Bar(
            int(r["ts"].timestamp()),
            float(r["open"]),
            float(r["high"]),
            float(r["low"]),
            float(r["close"]),
            0.0,
        )
        for r in reversed(rows)
    ]


async def in_trade(pool: Any, symbol: str) -> str | None:
    """What the owner already has on this symbol on Delta, in words; None when nothing."""
    size = await pool.fetchval(
        "SELECT size FROM positions WHERE symbol = $1 AND size <> 0", symbol
    )  # fmt: skip
    if size:
        return f"you have a live {'BUY' if size > 0 else 'SELL'} open"
    waiting = await pool.fetchval(
        "SELECT side FROM orders WHERE symbol = $1 AND state IN ('open', 'pending')"
        " AND NOT coalesce(reduce_only, false) AND stop_order_type IS NULL LIMIT 1",
        symbol,
    )
    return f"your {str(waiting).upper()} order is waiting" if waiting else None


def _c(symbol: str, side: str, entry: float, size: float) -> Any:
    from engine.analysis import conviction as C

    d = 1 if side == "buy" else -1
    return C.Conviction(symbol, side, C.STRONG, [], entry,
                        round(entry - d * C.STOP_ATR * size, 1), size)  # fmt: skip


async def _one(pool: Any, bus: Any, sym: str, stream: str, now: datetime) -> bool:
    from engine.agents.setups.bot import far_target
    from engine.analysis import conviction as C

    going = [x for x in await strongsignals.signals(pool, sym, now=now) if x["status"] == "open"]
    if not going:
        return False
    s = going[-1]
    side, d, aid = s["side"], 1 if s["side"] == "buy" else -1, f"again:{sym}:{s['time']}"
    if await pool.fetchval(
        "SELECT 1 FROM market_calls WHERE source = $1 AND alert_id = $2", SOURCE, aid
    ):
        return False
    m15, h1, h4 = [await _bars(pool, sym, tf, now, n)
                   for tf, n in (("15m", BARS), ("1h", 600), ("4h", 300))]  # fmt: skip
    at = moment(d, s["time"], *(reads(b, SECONDS[tf]) for b, tf in
                                ((m15, "15m"), (h1, "1h"), (h4, "4h"))))  # fmt: skip
    if at is None or now.timestamp() - at[0] > FRESH_S:
        return False
    c = _c(sym, side, at[1], atr(h4, 14)[-1])
    word, up = ("BUY", "up") if d > 0 else ("SELL", "down")
    why = (f"the {word} from {s['entry']:,.1f} is still running; the 1h lost its trend and turned"
           f" {up} again, with the 4h and 15m")  # fmt: skip
    mine, usd = await in_trade(pool, sym), await C._cost(pool, c)
    v: dict[str, Any] = {"call": word, "idea_side": side, "agree": 0, "against": 0, "frames_n": 0,
                         "confidence": "high", "why": "", "frames": [], "rsi_1h": None}  # fmt: skip
    title = f"SECOND CHANCE {word} {NAMES.get(sym, sym)} at {c.entry:,.1f}"
    # its own record loses: graded only
    bad = (await alertlearn.guard(pool)).why(SOURCE, sym, side)
    await verdict.save(pool, SOURCE, aid, sym, v, c.entry, c.stop,
                       float(far_target(side, Decimal(str(c.entry)))), title,
                       f"hold: {bad}" if bad else None,
                       c.exits)  # fmt: skip
    if bad:
        return False
    try:
        await bus.publish_json(stream, SOURCE, {
            "severity": "important", "agent": aid, "id": aid, "title": title, "verdict": v,
            "symbol": sym, "side": side, "entry": c.entry, "stop": c.stop,
            "risk_points": abs(c.entry - c.stop), "why": why, "strategy": "conviction",
            "exit_plan": C.exit_words(c, usd), "trail_from": C.trail_from(c), "in_trade": mine,
            "verdict_card": f"**For when you missed the first one:** {why}.\n\n"
            f":door: **Exit:** {C.exit_words(c, usd)}",
        })  # fmt: skip
    except Exception:  # not sent: the next round tries again
        await pool.execute(
            "DELETE FROM market_calls WHERE source = $1 AND alert_id = $2", SOURCE, aid
        )
        raise
    return True


async def check(pool: Any, bus: Any, symbols: list[str], stream: str,
                now: datetime | None = None) -> list[str]:  # fmt: skip
    """Every 10 minutes: the second chance of each running STRONG, once."""
    sent = []
    for sym in symbols:
        try:
            if await _one(pool, bus, sym, stream, now or datetime.now(UTC)):
                sent.append(sym)
        except Exception:
            log.exception("second chance failed: %s", sym)
    return sent


async def latest(pool: Any, symbol: str, since: int) -> dict[str, Any] | None:
    """The second chance of the STRONG from `since`, while it is still running."""
    r = await pool.fetchrow(
        "SELECT created_at, entry, stop FROM market_calls WHERE source = $1 AND alert_id = $2"
        " AND outcome IS NULL AND review IS NULL",
        SOURCE, f"again:{symbol}:{since}",
    )  # fmt: skip
    return r and {"time": int(r["created_at"].timestamp()), "entry": float(r["entry"]),
                  "stop": float(r["stop"])}  # fmt: skip
