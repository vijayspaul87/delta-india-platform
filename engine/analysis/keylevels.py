"""Key levels learned from past prices: where the market turned before, and how often it
respected those prices when it came back.

From 1h candles (60 days): confirmed swing highs and lows (a bar whose high / low is the extreme
of `k` bars on each side) are clustered into levels (within half an ATR). Each level is then
tested on everything that happened after it formed: every time price came back to it, did it
bounce at least one ATR away (held) or close through it (broke)? A level is "strong" when it
held at least 60% of its tests with 2+ bounces (or formed from 3+ swings and was never
retested). Rebuilt once a day by the setups agent, so the knowledge grows as candles
accumulate: Jarvis, the chart watch and the pre-trade check read it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from engine.strategies.ta import Bar, atr, isna

SWING_K = 3  # bars each side for a confirmed swing
TOL_ATR = 0.5  # swings within this many ATR form one level
LOOK_AHEAD = 24  # bars to judge a test (24 h on 1h candles)


@dataclass
class Level:
    price: float
    lo: float
    hi: float
    touches: int  # swings that formed it
    tests: int = 0  # later returns to the level
    held: int = 0  # returns that bounced >= 1 ATR away
    broke: int = 0  # returns that closed through it
    first: int = 0  # time of its first swing
    last: int = 0  # time of its last swing or test

    @property
    def hold_rate(self) -> float | None:
        n = self.held + self.broke
        return round(self.held / n, 3) if n else None

    @property
    def strong(self) -> bool:
        hr = self.hold_rate
        if hr is None:  # never came back yet: strong only when 3+ swings formed it
            return self.touches >= 3
        return hr >= 0.6 and self.held >= 2

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "hold_rate": self.hold_rate, "strong": self.strong}

    @classmethod
    def from_row(cls, r: Any) -> Level:
        return cls(
            float(r["price"]), float(r["lo"]), float(r["hi"]), int(r["touches"]),
            int(r["tests"]), int(r["held"]), int(r["broke"]), int(r["first_ts"]),
            int(r["last_ts"]),
        )  # fmt: skip


def last_atr(bars: Sequence[Bar], n: int = 14) -> float | None:
    a = atr(bars, n)
    for v in reversed(a):
        if not isna(v):
            return float(v)
    return None


def swings(bars: Sequence[Bar], k: int = SWING_K) -> list[tuple[int, float, str]]:
    """Confirmed swings (time, price, 'H' | 'L'), oldest first."""
    out = []
    for i in range(k, len(bars) - k):
        win = bars[i - k : i + k + 1]
        if bars[i].high >= max(b.high for b in win):
            out.append((bars[i].time, bars[i].high, "H"))
        if bars[i].low <= min(b.low for b in win):
            out.append((bars[i].time, bars[i].low, "L"))
    return out


def cluster(points: list[tuple[int, float, str]], tol: float) -> list[Level]:
    """Greedy clustering of swing prices (sorted) within `tol` of the cluster's mean."""
    levels: list[Level] = []
    group: list[tuple[int, float, str]] = []

    def flush() -> None:
        if group:
            ps = [p for _, p, _ in group]
            ts = [t for t, _, _ in group]
            levels.append(
                Level(sum(ps) / len(ps), min(ps), max(ps), len(group), first=min(ts), last=max(ts))
            )

    for pt in sorted(points, key=lambda x: x[1]):
        if group and pt[1] - sum(p for _, p, _ in group) / len(group) > tol:
            flush()
            group = []
        group.append(pt)
    flush()
    return levels


def score(lv: Level, bars: Sequence[Bar], a: float, look: int = LOOK_AHEAD) -> Level:
    """Count the returns to a level after it formed and whether each held or broke."""
    band_lo, band_hi = lv.lo - a * 0.15, lv.hi + a * 0.15
    i = next((j for j, b in enumerate(bars) if b.time > lv.first), len(bars))
    away = False
    while i < len(bars):
        b = bars[i]
        prev = bars[i - 1] if i else b
        if not away:
            away = b.low > band_hi + a * 0.5 or b.high < band_lo - a * 0.5
            i += 1
            continue
        if b.low <= band_hi and b.high >= band_lo:  # back at the level
            from_above = prev.close > lv.price
            lv.tests += 1
            lv.last = max(lv.last, b.time)
            verdict = None
            for c in bars[i : i + look]:
                if from_above:
                    if c.close < band_lo:
                        verdict = "broke"
                        break
                    if c.high >= lv.price + a:
                        verdict = "held"
                        break
                else:
                    if c.close > band_hi:
                        verdict = "broke"
                        break
                    if c.low <= lv.price - a:
                        verdict = "held"
                        break
            if verdict == "held":
                lv.held += 1
            elif verdict == "broke":
                lv.broke += 1
            away = False
        i += 1
    return lv


def find_levels(bars: Sequence[Bar], k: int = SWING_K, tol_atr: float = TOL_ATR) -> list[Level]:
    """Key levels from 1h candles (oldest first), lowest price first; only levels formed by
    2+ swings."""
    a = last_atr(bars)
    if not a or len(bars) < 2 * k + 20:
        return []
    levels = [lv for lv in cluster(swings(bars, k), a * tol_atr) if lv.touches >= 2]
    return [score(lv, bars, a) for lv in levels]


def nearest(
    levels: Sequence[Level], price: float, side: str, strong_only: bool = True
) -> Level | None:
    """The nearest level below (side 'below') or above ('above') the price."""
    cands = [
        lv
        for lv in levels
        if (not strong_only or lv.strong)
        and (lv.price < price if side == "below" else lv.price > price)
    ]
    if not cands:
        return None
    return min(cands, key=lambda lv: abs(lv.price - price))


def level_text(lv: Level, fmt: str = ",.1f") -> str:
    hr = lv.hold_rate
    held = f"held {lv.held} of {lv.held + lv.broke}" if hr is not None else "not retested yet"
    return f"{lv.price:{fmt}} ({lv.touches} swings, {held})"


# ---- stored per symbol (table key_levels)
async def rebuild(pool: Any, symbol: str, days: int = 60) -> list[Level]:
    """Rebuild a symbol's key levels from the last `days` of 1m candles (as 1h bars)."""
    from datetime import UTC, datetime, timedelta

    from engine.analysis.obsignals import has_mark
    from engine.strategies.data import load_1m
    from engine.strategies.ta import resample

    one = await load_1m(
        pool, symbol, datetime.now(UTC) - timedelta(days=days), mark=await has_mark(pool, symbol)
    )
    levels = find_levels(resample(one, 60)[:-1]) if one else []
    async with pool.acquire() as con, con.transaction():
        await con.execute("DELETE FROM key_levels WHERE symbol = $1", symbol)
        await con.executemany(
            "INSERT INTO key_levels (symbol, price, lo, hi, touches, tests, held, broke,"
            " hold_rate, strong, first_ts, last_ts)"
            " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)",
            [(symbol, lv.price, lv.lo, lv.hi, lv.touches, lv.tests, lv.held, lv.broke,
              lv.hold_rate, lv.strong, lv.first, lv.last) for lv in levels],
        )  # fmt: skip
    return levels


async def load(pool: Any, symbol: str) -> list[Level]:
    return [
        Level.from_row(r)
        for r in await pool.fetch(
            "SELECT * FROM key_levels WHERE symbol = $1 ORDER BY price", symbol
        )
    ]


async def age_h(pool: Any, symbol: str) -> float | None:
    """Hours since the symbol's levels were rebuilt (None: never)."""
    v = await pool.fetchval(
        "SELECT extract(epoch FROM now() - max(updated_at)) / 3600 FROM key_levels"
        " WHERE symbol = $1",
        symbol,
    )
    return None if v is None else float(v)


async def refresh(pool: Any, symbols: Sequence[str], hours: float = 24) -> int:
    """Rebuild the levels older than a day; how many symbols were rebuilt."""
    n = 0
    for sym in symbols:
        age = await age_h(pool, sym)
        if age is None or age >= hours:
            n += bool(await rebuild(pool, sym))
    return n
