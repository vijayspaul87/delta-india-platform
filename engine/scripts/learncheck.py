"""Fill the learning screens now instead of waiting, and print one report to read or paste:

    bash scripts/server.sh learn

It replays ideas on saved prices (the exit scoreboard, the missed ideas), which the setups agent
also does by itself, then checks that prices, alerts and the learning jobs are alive. No AI call, no
order, no alert, no setting changed.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

from engine.analysis import alertlearn, calm, evolve, ideareplay, scoreboard
from engine.strategies.registry import CALM_STRATEGY, strategy_name

SYMBOLS = ("BTCUSD", "XAUTUSD")
FILL_S = 900  # the most time for the scoreboard; a second run goes on where this one stopped


async def fill(pool: Any, seconds: float = FILL_S) -> tuple[int, int]:
    """(scoreboard ideas replayed, missed ideas replayed)."""
    now, end, n = datetime.now(UTC), time.monotonic() + seconds, 0
    while time.monotonic() < end and (k := await scoreboard.refresh(pool, now)):
        n += k
        print(f"  scoreboard: {n} ideas replayed", flush=True)
    m = 0
    while time.monotonic() < end:  # the longest unread first; a short page is the last one
        k = await ideareplay.resolve(pool, now)
        m += k
        if k < 100 or m >= 1000:
            break
    return n, m


def _ago(ts: datetime | None, now: datetime) -> str:
    if ts is None:
        return "never"
    s = (now - ts).total_seconds()
    return f"{s / 60:.0f} min ago" if s < 5400 else f"{s / 3600:.0f} h ago" if s < 172_800 else (
        f"{s / 86400:.0f} days ago")  # fmt: skip


async def checks(pool: Any, now: datetime | None = None) -> list[tuple[bool, str]]:
    """(fine, what was found), each in one line."""
    now = now or datetime.now(UTC)
    out = []
    for s in SYMBOLS:
        ts = await pool.fetchval(
            "SELECT max(ts) FROM candles WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark", s
        )
        # gold rests on weekends, so only bitcoin's prices must be fresh
        fresh = ts is not None and (now - ts).total_seconds() < 900
        out.append((fresh or (s != "BTCUSD" and ts is not None), f"{s} prices: last one"
                    f" {_ago(ts, now)}"))  # fmt: skip
    for kind, name in (("signal.confluence", "confluence ideas"), ("signal.strong", "STRONG")):
        r = await pool.fetchrow(
            "SELECT count(*) FILTER (WHERE ts > $2::timestamptz - interval '7 days')::int AS n,"
            " max(ts) AS ts FROM alert_log WHERE kind = $1", kind, now,
        )  # fmt: skip
        out.append((r["ts"] is not None,
                    f"{name} sent: {r['n']} in 7 days, last {_ago(r['ts'], now)}"))  # fmt: skip
    for s in (*evolve.BOTS, CALM_STRATEGY):
        r = await pool.fetchrow(
            "SELECT s.state, s.paused, count(t.id) FILTER (WHERE t.opened_at > $2::timestamptz"
            " - interval '7 days')::int AS n, count(t.id) FILTER (WHERE t.closed_at IS NULL)::int"
            " AS open, max(t.opened_at) AS ts FROM strategies s LEFT JOIN bot_trades t"
            " ON t.strategy = s.name AND t.mode = 'paper' WHERE s.name = $1 GROUP BY 1, 2", s, now,
        )  # fmt: skip
        on = r is not None and r["state"] == "paper" and not r["paused"]
        out.append((on, f"{strategy_name(s)}: " + (
            f"{r['n']} paper trades in 7 days, {r['open']} open, last {_ago(r['ts'], now)}" if on
            else "NOT trading on paper")))  # fmt: skip
    for s in SYMBOLS:  # the calm-month bot needs the past year's hourly prices
        m = await calm.state(pool, s, now)
        out.append((m["calm"] is not None, f"{s} month: {calm.words(m)}"))
    ts = await pool.fetchval("SELECT max(ts) FROM alert_learning")
    out.append((ts is not None and (now - ts).total_seconds() < 2 * 86400,
                f"alerts learned from their results: last {_ago(ts, now)}"))  # fmt: skip
    # a new idea is first read after the next 4h candle
    left, total = await pool.fetchrow(
        "SELECT count(*) FILTER (WHERE runs = '{}')::int, count(*)::int FROM exit_ideas"
        " WHERE at < $1::timestamptz - interval '5 hours'", now,
    )  # fmt: skip
    out.append((left == 0, f"exit scoreboard: {total - left} of {total} ideas have prices"))
    return out


async def report(pool: Any) -> str:
    lines = ["== Checks"]
    lines += [f"{'OK  ' if ok else 'LOOK'} {what}" for ok, what in await checks(pool)]
    lines += ["", "== Exit scoreboard", scoreboard.text(await scoreboard.board(pool))]
    lines += ["", "== Self-improvement", evolve.text(await evolve.board(pool))]
    lines += ["", "== What the alerts learned", alertlearn.text(await alertlearn.board(pool))]
    lines += ["", "== Missed ideas, 30 days", ideareplay.text(await ideareplay.board(pool, 30))]
    return "\n".join(lines)


async def main() -> None:  # pragma: no cover - server.sh learn
    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    pool = await connect_pool(get_settings().postgres_dsn, max_size=2)
    try:
        print("Filling from saved prices (up to 15 minutes the first time)...", flush=True)
        n, m = await fill(pool)
        print(f"Done: {n} scoreboard ideas and {m} missed ideas replayed.\n")
        print(await report(pool))
        print("\nLOOK = worth a look; paste this whole report to Claude if you are not sure.")
    finally:
        await pool.close()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
