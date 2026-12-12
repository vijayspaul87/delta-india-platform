"""Short-term entry setup for BTC / ETH (Mattermost `/entry` and auto-posted setups).

Rule-based, not a prediction. Direction only with the bigger trend (1h and 4h agree);
the entry is a pullback to the 3m EMA 20 inside a zone half a 5m ATR deep; "ready" when a
1m candle has just closed back across the EMA after touching the zone, "wait" (a resting
limit at the EMA) while price is still away from it. Stop-loss and take-profit come from the
Risk page (its per-symbol points table, else default_stop_pct and reward_risk); the R:R is
shown after fees (maker entry and take-profit, taker stop) and setups that fees make poor
(< 1:1) are skipped. Valid 15 min.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from engine.analysis.trend import Report, load_report
from engine.common.trading.brackets import load_preset
from engine.common.trading.limits import LimitStore
from engine.strategies.ta import Bar, atr, ema, resample

VALID_S = 15 * 60


@dataclass
class Setup:
    symbol: str
    status: str  # ready | wait | no_trade | skip
    side: str = ""  # buy | sell
    entry: float = 0.0
    stop_loss: float = 0.0
    take_profit: float = 0.0
    rr: float = 0.0
    rr_after_fees: float = 0.0
    trigger: str = ""
    reason: str = ""
    notes: list[str] = field(default_factory=list)
    price: float = 0.0
    created: int = 0  # epoch s
    valid_until: int = 0

    @property
    def tradable(self) -> bool:
        return self.status in ("ready", "wait")

    @property
    def id(self) -> str:
        key = f"{self.symbol}|{self.side}|{self.entry:.2f}|{self.created // 300}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:10]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"id": self.id}


def _tick(v: float, tick: float | None) -> float:
    if not tick:
        return round(v, 2)
    t = Decimal(str(tick))
    return float((Decimal(str(v)) / t).quantize(Decimal(1), ROUND_HALF_UP) * t)


def htf_direction(report: Report | None) -> int:
    """+1 / -1 when the 1h and 4h trends agree, else 0."""
    if report is None:
        return 0
    trends = [f.trend for f in report.frames if f.tf in ("1h", "4h")]
    if trends and all(t == 1 for t in trends):
        return 1
    if trends and all(t == -1 for t in trends):
        return -1
    return 0


def build(
    symbol: str,
    m1: list[Bar],
    report: Report | None,
    *,
    stop_pct: float,
    rr: float,
    maker: float = 0.0002,
    taker: float = 0.0005,
    tick: float | None = None,
    now: int | None = None,
    preset: tuple[float, float] | None = None,
) -> Setup:
    now = now if now is not None else (m1[-1].time + 60 if m1 else 0)
    base = Setup(symbol, "no_trade", created=now, valid_until=now + VALID_S)
    if len(m1) < 150:
        base.reason = "not enough 1m candles yet"
        return base
    base.price = price = m1[-1].close
    d = htf_direction(report)
    if d == 0:
        base.reason = "1h and 4h trends disagree: no trade"
        return base
    m5, m3 = resample(m1, 5), resample(m1, 3)
    c5 = [b.close for b in m5]
    if (c5[-1] - ema(c5, 20)[-1]) * d < 0:
        base.reason = f"5m is against the {'up' if d > 0 else 'down'}trend: wait for it to turn"
        return base
    e3 = ema([b.close for b in m3], 20)[-1]
    a5 = atr(m5, 14)[-1]
    far = e3 - d * 0.5 * a5  # deep edge of the pullback zone
    recent = m1[-5:]
    touched = (min(b.low for b in recent) <= e3) if d > 0 else (max(b.high for b in recent) >= e3)
    reclaimed = (m1[-1].close - e3) * d > 0 and (m1[-2].close - e3) * d <= 0
    s = base
    s.side = "buy" if d > 0 else "sell"
    if (price - far) * d < 0:
        s.reason = "pulled back deeper than the zone: trend may be failing, no trade"
        return s
    if touched and reclaimed:
        s.status, s.entry = "ready", price
        s.trigger = (
            "triggered: 1m closed back " + ("above" if d > 0 else "below") + " the 3m EMA 20"
        )
    elif (price - e3) * d > 0:
        s.status, s.entry = "wait", e3
        s.trigger = (
            f"limit at the 3m EMA 20; best if a 1m candle then closes back "
            f"{'above' if d > 0 else 'below'} it"
        )
    else:
        s.status, s.entry = "wait", price
        s.trigger = (
            f"in the zone; enter on a 1m close back {'above' if d > 0 else 'below'} {e3:,.1f}"
        )
    entry = _tick(s.entry, tick)
    dist, target = preset if preset else (entry * stop_pct / 100, entry * stop_pct / 100 * rr)
    s.entry = entry
    s.stop_loss = _tick(entry - d * dist, tick)
    s.take_profit = _tick(entry + d * target, tick)
    risk, reward = abs(entry - s.stop_loss), abs(s.take_profit - entry)
    fee_in, fee_tp, fee_sl = entry * maker, s.take_profit * maker, s.stop_loss * taker
    s.rr = reward / risk if risk else 0.0
    s.rr_after_fees = (reward - fee_in - fee_tp) / (risk + fee_in + fee_sl) if risk else 0.0
    swing = [b.low for b in m1[-15:]] if d > 0 else [b.high for b in m1[-15:]]
    edge = min(swing) if d > 0 else max(swing)
    if (s.stop_loss - edge) * d > 0:
        s.notes.append(f"SL sits inside the last 15 min range ({edge:,.1f}): noise can hit it")
    if a5 and dist < a5:
        s.notes.append(f"SL distance {dist:,.1f} is under one 5m ATR ({a5:,.1f})")
    if s.rr_after_fees < 1:
        s.status = "skip"
        s.reason = f"fees leave R:R {s.rr_after_fees:.2f}: widen the stop on the Risk page"
    return s


async def load_setup(pool: Any, symbol: str) -> tuple[Setup, int]:
    """The current setup for a symbol and the Risk page's default order size."""
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND NOT is_mark ORDER BY ts DESC LIMIT 400",
        symbol,
    )
    m1 = [
        Bar(
            int(r["ts"].timestamp()),
            float(r["open"]),
            float(r["high"]),
            float(r["low"]),
            float(r["close"]),
            float(r["volume"] or 0),
        )
        for r in reversed(rows)
    ]
    lim = await LimitStore(pool).load(symbol)
    p = await pool.fetchrow("SELECT tick_size, raw FROM products WHERE symbol = $1", symbol)
    raw: dict[str, Any] = {}
    if p and p["raw"]:
        raw = json.loads(p["raw"]) if isinstance(p["raw"], str) else dict(p["raw"])
    s = build(
        symbol,
        m1,
        await load_report(pool, symbol),
        stop_pct=float(lim.default_stop_pct),
        rr=float(lim.reward_risk),
        maker=float(raw.get("maker_commission_rate") or 0.0002),
        taker=float(raw.get("taker_commission_rate") or 0.0005),
        tick=float(p["tick_size"]) if p and p["tick_size"] else None,
        now=int(time.time()),
        preset=(float(pr[0]), float(pr[1])) if (pr := await load_preset(pool, symbol)) else None,
    )
    return s, lim.default_order_size
