"""Short-term entry setup for BTC / ETH (Mattermost `/entry` and auto-posted setups).

Rule-based, not a prediction. Direction only with the bigger trend (1h and 4h agree);
the entry is a pullback to the 7m EMA 20 inside a zone half a 7m ATR deep; "ready" when a
closed trigger candle (7m by default, Bot page) has just closed back across the EMA after
touching the zone, for that candle's whole life (so a check every minute sees it); "wait" (a
resting limit at the EMA) while price is still away from it. Stop-loss and take-profit come from the
Risk page (its per-symbol points table, else default_stop_pct and reward_risk); the R:R is
shown after fees (maker entry and take-profit, taker stop) and setups that fees make poor
(< 1:1) are skipped. Valid 15 min.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from engine.analysis.trend import Report, load_report
from engine.common.trading.brackets import load_preset
from engine.common.trading.limits import LimitStore
from engine.strategies.ta import Bar, atr, ema, resample

VALID_S = 15 * 60
ENTRY_TF, FILTER_TF = 7, 15  # minutes; the owner, 2026-12-30: 7m for entries, 3m nowhere
log = logging.getLogger("entry")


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
    basis: str = ""  # where the stop and target come from, in plain words
    trigger_bar: int = 0  # READY: start of the closed candle that triggered it

    @property
    def tradable(self) -> bool:
        return self.status in ("ready", "wait")

    @property
    def id(self) -> str:
        if self.trigger_bar:  # READY: one id per trigger candle, so the bot takes it once
            key = f"{self.symbol}|{self.side}|ready|{self.trigger_bar}"
        else:
            key = f"{self.symbol}|{self.side}|{self.entry:.2f}|{self.created // 300}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:10]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"id": self.id}


def _tick(v: float, tick: float | None) -> float:
    if not tick:
        return round(v, 2)
    t = Decimal(str(tick))
    return float((Decimal(str(v)) / t).quantize(Decimal(1), ROUND_HALF_UP) * t)


TrendTf = Literal["15m", "1h", "4h", "1d"]
DEFAULT_TFS: tuple[TrendTf, ...] = ("1h", "4h")


class StrategyParams(BaseModel):
    """The pullback strategy's settings (Bot page -> Strategy), with safe ranges."""

    model_config = ConfigDict(extra="forbid")

    trend_tfs: list[TrendTf] = Field(default_factory=lambda: list(DEFAULT_TFS), min_length=1)
    direction: Literal["both", "long", "short"] = "both"
    filter_ema: int = Field(default=20, ge=5, le=200)
    entry_ema: int = Field(default=20, ge=5, le=200)
    zone_atr: float = Field(default=0.5, ge=0.1, le=3)
    touch_bars: int = Field(default=5, ge=1, le=30)
    # READY on a CLOSED candle of this size crossing back over the entry EMA (was the forming
    # 1m candle: READY flickered for seconds and the bot, checking once a minute, missed it)
    trigger_minutes: int = Field(default=ENTRY_TF, ge=5, le=30)
    min_rr_after_fees: float = Field(default=1.0, ge=0.5, le=5)
    valid_min: int = Field(default=15, ge=5, le=60)
    symbols: list[str] = Field(default_factory=list)  # empty = every recorded symbol


async def load_params(pool: Any) -> StrategyParams:
    raw = await pool.fetchval("SELECT params FROM bot_config WHERE id = 1")
    data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    try:
        return StrategyParams.model_validate(data)
    except ValueError:
        log.warning("invalid strategy params in bot_config: using the defaults")
        return StrategyParams()


def htf_direction(report: Report | None, tfs: tuple[str, ...] = ("1h", "4h")) -> int:
    """+1 / -1 when the trend timeframes agree (default 1h and 4h), else 0."""
    if report is None:
        return 0
    trends = [f.trend for f in report.frames if f.tf in tfs]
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
    params: StrategyParams | None = None,
) -> Setup:
    sp = params or StrategyParams()
    now = now if now is not None else (m1[-1].time + 60 if m1 else 0)
    base = Setup(symbol, "no_trade", created=now, valid_until=now + sp.valid_min * 60)
    if len(m1) < FILTER_TF * 20:
        base.reason = "not enough 1m candles yet"
        return base
    base.price = price = m1[-1].close
    d = htf_direction(report, tuple(sp.trend_tfs))
    if d == 0:
        base.reason = f"{' and '.join(sp.trend_tfs)} trends disagree: no trade"
        return base
    if (sp.direction == "long" and d < 0) or (sp.direction == "short" and d > 0):
        base.reason = f"{'shorts' if d < 0 else 'longs'} are switched off (Strategy settings)"
        return base
    mf, me = resample(m1, FILTER_TF), resample(m1, ENTRY_TF)
    cf = [b.close for b in mf]
    if (cf[-1] - ema(cf, sp.filter_ema)[-1]) * d < 0:
        base.reason = (
            f"{FILTER_TF}m is against the {'up' if d > 0 else 'down'}trend: wait for it to turn"
        )
        return base
    avg = ema([b.close for b in me], sp.entry_ema)[-1]
    a = atr(me, 14)[-1]
    far = avg - d * sp.zone_atr * a  # deep edge of the pullback zone
    tm = sp.trigger_minutes
    # closed trigger candles only (the forming one would flicker across the EMA)
    trig = [b for b in resample(m1, tm) if b.time + tm * 60 <= now]
    # a touch of the zone up to the trigger: the last touch_bars 1m bars plus two trigger
    # candles' worth (READY stays for a whole trigger candle, so the touch may be older)
    recent = m1[-(sp.touch_bars + 2 * tm) :]
    touched = (min(b.low for b in recent) <= avg) if d > 0 else (max(b.high for b in recent) >= avg)
    # the newest closed trigger candle closed back across the EMA (the one before did not),
    # and price is still on that side now
    reclaimed = (
        len(trig) >= 2
        and (trig[-1].close - avg) * d > 0
        and (trig[-2].close - avg) * d <= 0
        and (price - avg) * d > 0
    )
    s = base
    s.side = "buy" if d > 0 else "sell"
    if (price - far) * d < 0:
        s.reason = "pulled back deeper than the zone: trend may be failing, no trade"
        return s
    if touched and reclaimed:
        s.status, s.entry = "ready", price
        s.trigger_bar = trig[-1].time
        s.trigger = (
            f"price {'dipped' if d > 0 else 'bounced'}, then a {tm}m candle closed back "
            + ("above" if d > 0 else "below")
            + f" its average ({ENTRY_TF}m EMA {sp.entry_ema}), with the "
            + ("uptrend" if d > 0 else "downtrend")
        )
    elif (price - avg) * d > 0:
        s.status, s.entry = "wait", avg
        s.trigger = (
            f"limit at the {ENTRY_TF}m EMA {sp.entry_ema}; best if a {tm}m candle then closes back "
            f"{'above' if d > 0 else 'below'} it"
        )
    else:
        s.status, s.entry = "wait", price
        s.trigger = (
            f"in the zone; enter on a {tm}m close back {'above' if d > 0 else 'below'} {avg:,.1f}"
        )
    entry = _tick(s.entry, tick)
    dist, target = preset if preset else (entry * stop_pct / 100, entry * stop_pct / 100 * rr)
    s.basis = (
        f"the {dist:,.10g} and {target:,.10g} points set on your Risk page, not read from the chart"
        if preset
        else f"your Risk page's {stop_pct:g}% stop and {rr:g} times that as target,"
        " not read from the chart"
    )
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
        s.notes.append(
            f"Tight stop: price was at {edge:,.1f} in the last 15 minutes, past this stop"
        )
    if a and dist < a:
        s.notes.append(
            f"Tight stop: a normal {ENTRY_TF}m candle moves {a:,.1f} points,"
            f" the stop is {dist:,.1f} away"
        )
    if s.rr_after_fees < sp.min_rr_after_fees:
        s.status = "skip"
        s.reason = f"fees leave R:R {s.rr_after_fees:.2f}: widen the stop on the Risk page"
    return s


async def load_setup(pool: Any, symbol: str) -> tuple[Setup, int]:
    """The current setup for a symbol and the Risk page's default order size."""
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND NOT is_mark ORDER BY ts DESC LIMIT 1500",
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
        params=await load_params(pool),
    )
    return s, lim.default_order_size
