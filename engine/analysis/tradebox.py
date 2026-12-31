"""The trade box on the chart: the newest STRONG or PROBABLE buy or sell that is still running, as a
green (what it can make) and a red (what it can lose) box, like the picture on the Mattermost alert.

Only alerts that said BUY or SELL (never a WAIT or a held one). A STRONG (4h) has no target: its
stop follows the price; it is gone when its trade ended. A PROBABLE (the best 30m confluence ideas)
is gone once its target or stop was touched, or after 48 h. Information only: it places nothing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import secondchance, strongsignals, trendturn, verdict
from engine.analysis.marketjournal import _bars

WORD = {"strong": "STRONG", "calm": "STRONG (calm month)", "probable": "PROBABLE"}


async def _probable(pool: Any, symbol: str, now: datetime) -> dict[str, Any] | None:
    """The newest PROBABLE; None when it is over (an older one is not brought back)."""
    r = await pool.fetchrow(
        "SELECT m.* FROM market_calls m WHERE m.source = 'signal.confluence' AND m.symbol = $1"
        " AND m.call <> 'WAIT' AND m.created_at > $2 AND EXISTS (SELECT 1 FROM alert_log a WHERE"
        " a.kind = m.source AND a.payload->>'id' = m.alert_id AND a.payload->>'strong' = 'true')"
        " ORDER BY m.created_at DESC LIMIT 1",
        symbol, now - timedelta(hours=verdict.GRADE_HOURS),
    )  # fmt: skip
    if r is None or r["outcome"] is not None:
        return None
    entry, stop, target = float(r["entry"]), float(r["stop"]), float(r["target"])
    bars = await _bars(pool, symbol, r["created_at"], now)
    if verdict.outcome(r["idea_side"], stop, target, bars)[0] in ("target", "stop"):
        return None
    return {"kind": "probable", "side": r["idea_side"], "time": int(r["created_at"].timestamp()),
            "entry": entry, "stop0": stop, "stop": stop, "target": target,
            "trail_from": None, "turned": False, "again": None}  # fmt: skip


async def box(pool: Any, symbol: str, now: datetime | None = None) -> dict[str, Any] | None:
    now = now or datetime.now(UTC)
    going = [x for x in (await strongsignals.signals(pool, symbol, now=now))
             if x["status"] == "open"]  # fmt: skip
    found = [await _probable(pool, symbol, now)]
    if going and found[0] and found[0]["side"] != going[-1]["side"]:
        found = []  # against the running STRONG: one direction at a time (alertroute.against)
    if going:
        s = going[-1]
        keys = ("kind", "side", "time", "entry", "stop0", "stop", "trail_from")
        turned = await trendturn.turned(pool, symbol, s, now) is not None
        found.append({k: s[k] for k in keys} | {
            "target": None, "turned": turned,
            "again": await secondchance.latest(pool, symbol, s["time"])})  # fmt: skip
    return max((x for x in found if x), key=lambda x: x["time"], default=None)


def text(symbol: str, b: dict[str, Any] | None) -> str:
    """For Jarvis."""
    if b is None:
        return f"{symbol}: no STRONG or PROBABLE trade is running, so the chart shows no box."
    d = 1 if b["side"] == "buy" else -1
    kept = (b["stop"] - b["entry"]) * d
    stop = (f"stop now {b['stop']:,.1f} (keeps {kept:,.1f} points)" if kept > 0
            else f"stop {b['stop']:,.1f} (loses {-kept:,.1f} points)")  # fmt: skip
    goal = (f"target {b['target']:,.1f} (makes {(b['target'] - b['entry']) * d:,.1f} points)"
            if b["target"] is not None
            else f"no target, the stop follows the price from {b['trail_from']:,.1f}")  # fmt: skip
    when = datetime.fromtimestamp(b["time"], UTC)
    turn = (" The 4h trend has turned against it; the stop still decides, tested: leaving at the"
            " turn made less." if b.get("turned") else "")  # fmt: skip
    if a := b.get("again"):
        turn += (f" Second chance to enter at {datetime.fromtimestamp(a['time'], UTC):%d %b %H:%M}"
                 f" UTC: {a['entry']:,.1f}, stop {a['stop']:,.1f}.")  # fmt: skip
    return (f"{symbol}: {WORD[b['kind']]} {b['side'].upper()} from {when:%d %b %H:%M} UTC, entry"
            f" {b['entry']:,.1f}, {stop}, {goal}.{turn} Before fees; an idea,"
            " not proven.")  # fmt: skip
