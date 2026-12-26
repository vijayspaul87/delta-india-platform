"""Where a trade was entered, as tags: the same few questions the reviewer keeps asking of every
strategy (Jarvis build list #13, #16, #19, #24, #26, #28), answered in one place.

Tags (all known at the entry, no look-ahead):
  counter_4h  against the 4h trend (EMA 50 against EMA 200);
  far_zone    a short more than FAR_ATR x ATR(1h) below the unbroken 30m supply zone (or none
              there), a long that far above demand;
  no_room     the 30m zone on the other side is less than ROOM_R x the risk away;
  tight_stop  the stop is closer than STOP_ATR x ATR(1h).

They are measured first: a tag never blocks a trade by itself. `groups` compares the trades with
and without each tag once there are MIN_GROUP of them.
"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.common import jsonx
from engine.strategies.bayes import BayesSettings, compute_bayes
from engine.strategies.data import load_resampled
from engine.strategies.ta import Bar, atr, ema, isna

FAR_ATR = 1.0
ROOM_R = 1.0
STOP_ATR = 0.8
MIN_GROUP = 20
CLEAR_R = 0.3  # this much worse than the other trades (and losing) is a clear difference
WARM_DAYS = 45  # the 4h EMA 200 needs ~33 days before the entry
SPAN_DAYS = 30  # trades tagged in one pass lie within this many days (memory)
NOT_A_TRADE = ("refused", "cancelled")
TAGS = {
    "counter_4h": "against the 4h trend",
    "far_zone": "far from a 30m zone",
    "no_room": "next zone closer than 1R",
    "tight_stop": "stop inside the 1h noise",
}


@dataclass
class EntryContext:
    """Bars of 30m, 1h and 4h (closed ones count; a bar is known at its close)."""

    z30: Sequence[Bar]
    h1: Sequence[Bar]
    h4: Sequence[Bar]

    def __post_init__(self) -> None:
        zb = compute_bayes(self.z30, BayesSettings()) if self.z30 else None
        self.demand = zb.demand if zb else []
        self.supply = zb.supply if zb else []
        self.t30 = [b.time + 1800 for b in self.z30]
        self.t1 = [b.time + 3600 for b in self.h1]
        self.t4 = [b.time + 14400 for b in self.h4]
        self.a1 = atr(self.h1, 14)
        close = [b.close for b in self.h4]
        self.fast, self.slow = ema(close, 50), ema(close, 200)

    def tags(self, t: int, side: str, entry: float, stop: float) -> dict[str, bool]:
        """Tag -> yes / no at unix time `t`; a tag that cannot be judged is left out."""
        out: dict[str, bool] = {}
        d = 1 if side == "buy" else -1
        k = bisect.bisect_right(self.t4, t) - 1
        if k >= 0 and not isna(self.slow[k]):
            out["counter_4h"] = (self.fast[k] - self.slow[k]) * d < 0
        i = bisect.bisect_right(self.t1, t) - 1
        a = self.a1[i] if i >= 0 else float("nan")
        risk = (entry - stop) * d
        if not isna(a) and a > 0 and risk > 0:
            out["tight_stop"] = risk < STOP_ATR * a
        j = bisect.bisect_right(self.t30, t) - 1
        if j < 0:
            return out
        mine = self.demand[j] if d == 1 else self.supply[j]
        other = self.supply[j] if d == 1 else self.demand[j]
        if not isna(a) and a > 0:
            edge = None if mine is None else (mine.top if d == 1 else mine.btm)
            out["far_zone"] = edge is None or (entry - edge) * d > FAR_ATR * a
        if risk > 0:
            near = None if other is None else (other.btm if d == 1 else other.top)
            out["no_room"] = near is not None and 0 <= (near - entry) * d < ROOM_R * risk
        return out


def groups(rows: Sequence[tuple[dict[str, bool], float]]) -> list[dict[str, Any]]:
    """Per tag: average R of the trades with it and without it (rows: tags, R after fees)."""
    out = []
    for tag, label in TAGS.items():
        yes = [r for g, r in rows if g.get(tag) is True]
        no = [r for g, r in rows if g.get(tag) is False]
        out.append({
            "tag": tag, "label": label, "n": len(yes), "others": len(no),
            "avg_r": round(sum(yes) / len(yes), 3) if yes else None,
            "others_r": round(sum(no) / len(no), 3) if no else None,
            "enough": len(yes) >= MIN_GROUP and len(no) >= MIN_GROUP,
        })  # fmt: skip
    return out


async def tag_new(pool: Any, now: datetime | None = None, limit: int = 200) -> int:
    """Tag filled bot trades that have no tags yet (every strategy, paper and live; also old
    ones, oldest first, as far as the stored candles go). Uses only what was known then."""
    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT t.id, t.symbol, t.side, t.entry::float8 AS entry, t.filled_at,"
        " (t.risk_usd / nullif(t.size * coalesce(p.contract_value, 1), 0))::float8 AS risk"
        " FROM bot_trades t LEFT JOIN products p ON p.symbol = t.symbol"
        " WHERE t.tags IS NULL AND t.filled_at IS NOT NULL AND t.filled_at < $1"
        " AND (t.result IS NULL OR NOT (t.result = ANY($2::text[])))"
        " ORDER BY t.filled_at LIMIT $3",
        now - timedelta(minutes=2), list(NOT_A_TRADE), limit,
    )  # fmt: skip
    done = 0
    for sym in sorted({r["symbol"] for r in rows}):
        mine = [r for r in rows if r["symbol"] == sym]
        first = mine[0]["filled_at"]
        mine = [r for r in mine if r["filled_at"] < first + timedelta(days=SPAN_DAYS)]
        _, bars = await load_resampled(pool, sym, first - timedelta(days=WARM_DAYS),
                                       mine[-1]["filled_at"], [30, 60, 240])  # fmt: skip
        ctx = EntryContext(bars[30], bars[60], bars[240])
        for r in mine:
            d = 1 if r["side"] == "buy" else -1
            # the first stop, from the risk: the stored stop may have been moved since
            stop = r["entry"] - d * float(r["risk"] or 0)
            got = ctx.tags(int(r["filled_at"].timestamp()), r["side"], r["entry"], stop)
            await pool.execute("UPDATE bot_trades SET tags = $2::jsonb WHERE id = $1", r["id"],
                               jsonx.dumps(got).decode())  # fmt: skip
            done += 1
    return done


def verdict(g: dict[str, Any]) -> str:
    """few | worse | same, by fixed rules."""
    if not g["enough"]:
        return "few"
    worse = g["avg_r"] < 0 and g["avg_r"] <= g["others_r"] - CLEAR_R
    return "worse" if worse else "same"


async def board(pool: Any, days: int = 90) -> dict[str, Any]:
    """Closed trades of the last `days`, grouped by tag, with a verdict per tag."""
    rows = await pool.fetch(
        "SELECT tags, r_mult::float8 AS r FROM bot_trades WHERE tags IS NOT NULL"
        " AND r_mult IS NOT NULL AND closed_at >= now() - make_interval(days => $1)"
        " AND NOT (result = ANY($2::text[]))",
        days, list(NOT_A_TRADE),
    )  # fmt: skip
    data = [
        (jsonx.loads(r["tags"]) if isinstance(r["tags"], str | bytes) else r["tags"], r["r"])
        for r in rows
    ]
    out = groups(data)
    return {"days": days, "trades": len(data), "min_group": MIN_GROUP,
            "tags": [{**g, "verdict": verdict(g)} for g in out]}  # fmt: skip


SAYS = {"few": "too few trades to judge", "worse": "clearly worse", "same": "no clear difference"}


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    if not b["trades"]:
        return f"No tagged closed trades in the last {b['days']} days yet."
    out = [f"Where the bots entered, {b['trades']} closed trades in {b['days']} days, average R"
           " after fees:"]  # fmt: skip
    for g in b["tags"]:
        a = "-" if g["avg_r"] is None else f"{g['avg_r']:+.2f}R"
        o = "-" if g["others_r"] is None else f"{g['others_r']:+.2f}R"
        out.append(f"- {g['label']}: {a} over {g['n']}; the others {o} over {g['others']}:"
                   f" {SAYS[g['verdict']]}")  # fmt: skip
    out.append("On two years of prices none of these filters made a real difference that held on"
               " older prices (docs/strategies/entry_filters.md), so they only measure; a tag that"
               " stays clearly worse is worth a filter.")  # fmt: skip
    return "\n".join(out)
