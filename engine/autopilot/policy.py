"""The autopilot's trading rules, as pure functions (the agent and the review both use them).

Stop-loss design (plan_trade): start from the setup's own structural stop (beyond the zone /
level / candle that made the idea), then
  * widen it to at least min_stop_atr x ATR and min_stop_pct of price (inside the noise a stop
    is hit by chance),
  * skip the trade when the structure needs more than max_stop_pct (the reward would not pay
    for the risk),
  * round it to the tick, away from the entry.
Take-profit: tp_r x the risk from the entry.

While open (manage_bar, one closed 1m candle at a time, as on the exchange):
  * stop first, then target (a candle touching both counts as stopped: we cannot know which
    came first),
  * at +be_r R the stop goes to the entry: a winner never turns into a loss,
  * from +trail_after_r R the stop trails trail_atr x ATR behind the best price: let profits
    run, give back little,
  * after max_hold_min the trade is closed at market: dead money,
  * invalidated (agent): the 4h trend turns against a losing trade -> closed at market.
Every exit has a reason, and the best / worst move (MFE / MAE, in R) is tracked: the review
learns better exits from them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from engine.autopilot.profiles import Exits, Profile


def round_away(price: float, tick: float, side: str, *, stop: bool) -> float:
    """Round to the tick: a stop away from the entry (never tighter), a target toward it."""
    if tick <= 0:
        return price
    q = price / tick
    long = side == "buy"
    down = (long and stop) or (not long and not stop)
    n = math.floor(q + 1e-9) if down else math.ceil(q - 1e-9)
    return round(n * tick, 10)


def plan_trade(
    p: Profile,
    exits: Exits,
    side: str,
    entry: float,
    structure_stop: float,
    atr: float | None,
    tick: float,
) -> tuple[dict[str, Any] | None, str]:
    """(plan, why): the SL / TP for a trade at `entry`, or (None, why not)."""
    d = 1 if side == "buy" else -1
    raw = (entry - structure_stop) * d
    if raw <= 0:
        return None, "price is already beyond the setup's stop"
    floor_pts = max(entry * p.min_stop_pct / 100, (atr or 0) * p.min_stop_atr)
    risk = max(raw, floor_pts)
    method = "structure" if raw >= floor_pts else (
        "ATR floor" if (atr or 0) * p.min_stop_atr >= entry * p.min_stop_pct / 100 else "% floor"
    )  # fmt: skip
    if risk > entry * p.max_stop_pct / 100:
        return None, (
            f"the structure needs a {raw / entry * 100:.2f}% stop, more than the"
            f" {p.max_stop_pct}% allowed on {p.symbol}"
        )
    stop = round_away(entry - d * risk, tick, side, stop=True)
    risk = abs(entry - stop)
    tp = round_away(entry + d * exits.tp_r * risk, tick, side, stop=False)
    return {
        "entry": entry,
        "stop": stop,
        "tp": tp,
        "risk_pts": round(risk, 8),
        "risk_pct": round(risk / entry * 100, 3),
        "unit": p.unit,
        "risk_units": p.units(risk),
        "tp_units": p.units(tp - entry),
        "risk_atr": round(risk / atr, 2) if atr else None,
        "atr": atr,
        "structure_stop": structure_stop,
        "stop_method": method,
        "exits": exits.as_dict(),
    }, f"stop from {method}"


def size_for(risk_usd: float, risk_pts: float, contract_value: float, cap: int = 100_000) -> int:
    """Contracts so that the stop loses about risk_usd (rounded down); 0 = cannot."""
    per = risk_pts * contract_value
    if per <= 0:
        return 0
    return max(0, min(int(risk_usd / per), cap))


@dataclass
class Live:
    """An open trade's running state (kept in bot_trades.trail as JSON)."""

    side: str
    entry: float
    stop0: float
    stop: float
    tp: float
    atr: float
    opened: int  # unix s
    exits: Exits
    best: float = 0.0
    worst: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.best = self.best or self.entry
        self.worst = self.worst or self.entry

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop0)

    def r_at(self, price: float) -> float:
        d = 1 if self.side == "buy" else -1
        return (price - self.entry) * d / self.risk if self.risk else 0.0

    @property
    def mfe_r(self) -> float:
        return max(0.0, self.r_at(self.best))

    @property
    def mae_r(self) -> float:
        return max(0.0, -self.r_at(self.worst))

    def stop_reason(self) -> str:
        d = 1 if self.side == "buy" else -1
        if (self.stop - self.stop0) * d <= 0:
            return "sl"
        return "be" if abs(self.stop - self.entry) < 1e-9 else "trail"

    def to_json(self) -> dict[str, Any]:
        return {
            "side": self.side, "entry": self.entry, "stop0": self.stop0, "stop": self.stop,
            "tp": self.tp, "atr": self.atr, "opened": self.opened, "exits": self.exits.as_dict(),
            "best": self.best, "worst": self.worst,
        }  # fmt: skip

    @classmethod
    def from_json(cls, j: dict[str, Any]) -> Live:
        return cls(
            j["side"], float(j["entry"]), float(j["stop0"]), float(j["stop"]), float(j["tp"]),
            float(j.get("atr") or 0), int(j["opened"]), Exits.from_dict(j.get("exits"), Exits()),
            float(j.get("best") or 0), float(j.get("worst") or 0),
        )  # fmt: skip


def manage_bar(
    t: Live, time_s: int, high: float, low: float, close: float, tick: float = 0.0
) -> tuple[str, float] | None:
    """One closed 1m candle: (exit reason, price) when the trade ends, else None (the stop may
    have moved: an event is added to t.events)."""
    long = t.side == "buy"
    d = 1 if long else -1
    if (low <= t.stop) if long else (high >= t.stop):
        t.worst = min(t.worst, low) if long else max(t.worst, high)
        return t.stop_reason(), t.stop
    if (high >= t.tp) if long else (low <= t.tp):
        t.best = t.tp
        return "tp", t.tp
    t.best = max(t.best, high) if long else min(t.best, low)
    t.worst = min(t.worst, low) if long else max(t.worst, high)
    gain_r = t.r_at(t.best)
    ex = t.exits
    if ex.be_r > 0 and gain_r >= ex.be_r and (t.entry - t.stop) * d > 0:
        t.stop = t.entry
        t.events.append({"t": time_s, "e": "be", "stop": t.stop, "r": round(gain_r, 2)})
    if ex.trail_after_r > 0 and t.atr > 0 and gain_r >= ex.trail_after_r:
        new = t.best - d * ex.trail_atr * t.atr
        if tick:
            new = round_away(new, tick, t.side, stop=True)
        if (new - t.stop) * d > 0:
            t.stop = new
            t.events.append({"t": time_s, "e": "trail", "stop": t.stop, "r": round(gain_r, 2)})
    if time_s + 60 - t.opened >= ex.max_hold_min * 60:
        return "time", close
    return None


def fees_r(entry: float, risk_pts: float, taker: float) -> float:
    """Round-trip fees (taker both ways, the worst case) in R."""
    return 2 * entry * taker / risk_pts if risk_pts > 0 else 0.0


def simulate(
    side: str,
    entry: float,
    stop0: float,
    atr: float,
    exits: Exits,
    bars: list[tuple[int, float, float, float]],
    opened: int,
    tick: float = 0.0,
) -> tuple[str, float, Live] | None:
    """Run a whole trade over 1m bars (time, high, low, close): (reason, R before fees, state),
    or None if the bars ran out while it was still open."""
    d = 1 if side == "buy" else -1
    risk = abs(entry - stop0)
    t = Live(side, entry, stop0, stop0, entry + d * exits.tp_r * risk, atr, opened, exits)
    for ts, h, lo, c in bars:
        hit = manage_bar(t, ts, h, lo, c, tick)
        if hit:
            return hit[0], t.r_at(hit[1]), t
    return None


def against_trend(side: str, trend: str | None) -> bool:
    return trend == ("down" if side == "buy" else "up")


def trend_reaction(
    t: Live, price: float, trend: str | None, tick: float = 0.0
) -> tuple[str, float | None] | None:
    """What to do with an open trade when the 4h trend has turned against it:
    ("close", None) while it is losing (cut it before the full stop), ("protect", stop) when it
    is in profit (stop to lock at least half the gain, never below break-even), else None."""
    if not against_trend(t.side, trend):
        return None
    r = t.r_at(price)
    if r < 0:
        return "close", None
    d = 1 if t.side == "buy" else -1
    lock = t.entry + d * max(0.0, r / 2) * t.risk
    if tick:
        lock = round_away(lock, tick, t.side, stop=True)
    if (lock - t.stop) * d > 0 and (price - lock) * d > 0:
        return "protect", lock
    return None


def lesson(
    reason: str,
    r: float,
    mfe_r: float,
    mae_r: float,
    setup: str,
    trend_in: str | None,
    hold_h: float,
) -> str:
    """One plain sentence on why a trade worked or failed: what the journal teaches."""
    s = setup or "the setup"
    tr = f"with the {trend_in} 4h trend" if trend_in in ("up", "down") else "with no clear trend"
    if reason == "tp":
        return f"Worked: {s} {tr} ran to the target ({r:+.2f}R)."
    if reason == "trail":
        return f"Worked: the trailing stop kept {r:+.2f}R of a +{mfe_r:.1f}R move when it turned."
    if reason == "be":
        return (
            f"No loss: it went +{mfe_r:.1f}R and came back; moving the stop to break-even"
            " saved a 1R loss."
        )
    if reason == "invalidated":
        return f"Cut early: the 4h trend turned, so it lost {r:+.2f}R instead of the full 1R."
    if reason == "time":
        return f"Went nowhere in {hold_h:.0f} h: cut at {r:+.2f}R to free the book."
    if reason == "sl":
        if mfe_r < 0.3:
            return (
                f"Failed fast: it never went for the trade (best +{mfe_r:.1f}R). {s} {tr}"
                " was wrong here: if this repeats, the playbook drops it."
            )
        if mfe_r < 1:
            return (
                f"Went +{mfe_r:.1f}R then reversed to the stop: a smaller target or an earlier"
                " break-even would have paid (the review tests that)."
            )
        return f"Reached +{mfe_r:.1f}R before failing: the exits gave the gain back."
    return f"Closed ({reason}) at {r:+.2f}R."
