"""Symbol profiles: what differs between BTCUSD and XAUTUSD, so each book is run on its own.

Distances are shown in each symbol's own units (owner's scale, 2026-12-17: "1000 in BTC is
equivalent to 10000"): BTCUSD in points (1 point = $1 of price, tick 0.5), XAUTUSD in pips
(1 pip = $0.01 of gold price, the tick): a 1000-point BTC move sits next to a 10000-pip
($100) gold move. What a point is worth depends on the
contract (products.contract_value: 0.001 BTC / 0.001 XAUT), so sizes and PnL are always worked
out from the product, never assumed. Stops are designed in ATR (each symbol's own volatility)
and kept inside a % band per symbol: gold moves about a third as much as bitcoin in a day, so
its band is tighter.

Gold (XAUT) trades on Delta all week, but the gold market behind it is closed from Friday
21:00 UTC to Sunday 22:00 UTC and pauses 21:00-22:00 UTC each weekday: thin, gappy prices.
The autopilot opens no gold trade then (an open one is still managed).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

# setup types the autopilot may take (the idea types with an entry and a stop)
SETUPS = ("idea", "retest", "failed", "confluence", "frvp", "filtered", "reversal", "pullback",
          "countertrend")  # fmt: skip
# setups that go against the 4h trend by design (judged by the playbook and the history replay)
COUNTER_SETUPS = ("reversal", "countertrend")
SETUP_NAMES = {
    "idea": "OB zone idea",
    "retest": "Retest",
    "failed": "False break",
    "confluence": "Confluence",
    "frvp": "FRVP POC",
    "filtered": "Near miss",
    "reversal": "Reversal",
    "pullback": "Trend pullback",
    "countertrend": "Counter-trend pullback",
}


def _always_open(_: datetime) -> str | None:
    return None


def gold_closed(ts: datetime) -> str | None:
    """Why no new gold trade now (the gold market behind XAUT is shut), else None."""
    t = ts.astimezone(UTC)
    wd, h = t.weekday(), t.hour  # Monday 0
    if wd == 5 or (wd == 4 and h >= 21) or (wd == 6 and h < 22):
        return "gold market closed for the weekend"
    if h == 21 and wd < 5:
        return "gold market daily break (21:00-22:00 UTC)"
    return None


@dataclass(frozen=True)
class Exits:
    """How a trade is run once open (the review may learn better values per symbol)."""

    tp_r: float = 3.0  # take-profit at this many R
    be_r: float = 1.0  # stop to entry once +be_r R (0 = never)
    trail_after_r: float = 1.5  # trail once +this R (0 = never)
    trail_atr: float = 1.5  # trailing distance in ATR
    max_hold_min: int = 12 * 60  # close at market after this (a trade that goes nowhere)

    def as_dict(self) -> dict[str, float]:
        return {
            "tp_r": self.tp_r,
            "be_r": self.be_r,
            "trail_after_r": self.trail_after_r,
            "trail_atr": self.trail_atr,
            "max_hold_min": self.max_hold_min,
        }

    @classmethod
    def from_dict(cls, d: dict[str, float] | None, base: Exits) -> Exits:
        if not d:
            return base
        known = {k: d[k] for k in base.as_dict() if k in d}
        return cls(**{**base.as_dict(), **known})  # type: ignore[arg-type]


@dataclass(frozen=True)
class Profile:
    symbol: str
    label: str
    min_stop_pct: float  # the stop at least this far (noise)
    max_stop_pct: float  # no trade when the structure needs more (poor R)
    min_stop_atr: float = 0.8
    atr_minutes: int = 15
    exits: Exits = field(default_factory=Exits)
    closed: Callable[[datetime], str | None] = _always_open
    signal_minutes: int = 7
    unit: str = "points"  # how distances are counted on this symbol (owner's scale)
    unit_size: float = 1.0  # price per unit: BTC 1 point = $1; gold 1 pip = $0.01

    def units(self, price_diff: float) -> float:
        """A price distance in this symbol's units (BTC 1000 points = $1000; gold 10000
        pips = $100)."""
        return round(abs(price_diff) / self.unit_size, 1)


def units_of(symbol: str, price_diff: float) -> tuple[float, str]:
    p = PROFILES.get(symbol)
    return (p.units(price_diff), p.unit) if p else (round(abs(price_diff), 6), "points")


PROFILES: dict[str, Profile] = {
    "BTCUSD": Profile("BTCUSD", "Bitcoin", min_stop_pct=0.25, max_stop_pct=1.5),
    "XAUTUSD": Profile(
        "XAUTUSD",
        "Gold (XAUT)",
        min_stop_pct=0.1,
        max_stop_pct=0.8,
        exits=Exits(tp_r=2.5, max_hold_min=8 * 60),
        closed=gold_closed,
        unit="pips",
        unit_size=0.01,
    ),
}
