"""Copy to live: paper settings that proved themselves become a card for the owner. Nothing is
copied without the owner's approval: the card is the same kind (strategy_params) as the weekly
tune-up's, saved through the Strategies route with its step-up.

Proven means all of this, for the paper settings exactly as they are now:
- forward: at least PROOF_TRADES paper trades opened and closed since they last changed, with a
  positive average R after fees (the bot ledger);
- backtest: better than the LIVE settings on the last tuneup.DAYS days by the tune-up's own rule
  (tuneup.passes: enough trades, a real gain after fees, both halves, drawdown), and better
  than them on older prices too, up to two years back (tuneup.check_older).

Never copied: the symbol and the size settings (risk %, max contracts). R says nothing about how
much to risk, so size stays the owner's. A rejected card is not repeated for REJECT_DAYS.
Runs after the nightly paper tuner; rules only, no AI.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from engine.analysis import tuneup
from engine.strategies.registry import SCHEMAS, strategy_name

PROOF_TRADES = 10  # these strategies trade once or twice a week: about six weeks of proof
REJECT_DAYS = 30
OWNERS = frozenset({"symbol", "risk_pct", "max_contracts"})


def _load(v: Any) -> dict[str, Any]:
    return dict(json.loads(v) if isinstance(v, str | bytes) else v or {})


def differences(name: str, live: dict[str, Any], paper: dict[str, Any]) -> dict[str, Any]:
    """The paper settings that differ from live (defaults filled in): key -> paper value. Without
    the ones that are only the owner's (OWNERS). No paper settings: none."""
    if not paper:
        return {}
    defaults = SCHEMAS[name][1]
    a, b = {**defaults, **live}, {**defaults, **paper}
    return {k: b[k] for k in defaults if k not in OWNERS and a[k] != b[k]}


def words(name: str, live: dict[str, Any], diff: dict[str, Any]) -> str:
    fields, defaults = SCHEMAS[name]
    labels = {f["key"]: f["label"] for f in fields}
    now = {**defaults, **live}
    return ", ".join(
        f"{tuneup.WORDS.get(k) or labels.get(k, k)} {tuneup._fmt(now[k])} -> {tuneup._fmt(v)}"
        for k, v in diff.items()
    )


async def progress(pool: Any) -> list[dict[str, Any]]:
    """Each strategy in the paper state whose paper settings differ from live: what differs and
    how far its proof is."""
    rows = await pool.fetch(
        "SELECT name, params, paper_params, paper_updated_at FROM strategies"
        " WHERE state = 'paper' ORDER BY name"
    )
    out = []
    for r in rows:
        name = r["name"]
        if name not in SCHEMAS:
            continue
        live, paper = _load(r["params"]), _load(r["paper_params"])
        diff = differences(name, live, paper)
        if not diff:
            continue
        defaults = SCHEMAS[name][1]
        symbol = {**defaults, **paper}["symbol"]
        t = await pool.fetchrow(
            "SELECT count(*) AS n, avg(r_mult)::float8 AS avg_r FROM bot_trades"
            " WHERE strategy = $1 AND symbol = $2 AND mode = 'paper' AND r_mult IS NOT NULL"
            " AND closed_at IS NOT NULL AND opened_at > $3",
            name, symbol, r["paper_updated_at"],
        )  # fmt: skip
        out.append({
            "strategy": name, "name": strategy_name(name), "args": diff,
            "what": words(name, live, diff), "since": r["paper_updated_at"],
            "trades": int(t["n"]), "need": PROOF_TRADES,
            "avg_r": round(t["avg_r"], 3) if t["avg_r"] is not None else None,
            "same_symbol": {**defaults, **live}["symbol"] == symbol,
        })  # fmt: skip
    return out


async def propose(pool: Any, bus: Any = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """Check every paper strategy that differs from live; a proven one gets a card. Returns
    [{strategy, note, proposal}]."""
    now = now or datetime.now(UTC)
    return [
        {"strategy": p["strategy"]} | await _check(pool, bus, p, now) for p in await progress(pool)
    ]


async def _check(pool: Any, bus: Any, p: dict[str, Any], now: datetime) -> dict[str, Any]:
    def no(note: str) -> dict[str, Any]:
        return {"note": note, "proposal": None}

    name = p["strategy"]
    if not p["same_symbol"]:
        return no("paper trades another symbol than live: not comparable")
    if p["trades"] < PROOF_TRADES:
        return no(f"{p['trades']} of {PROOF_TRADES} paper trades since the last change")
    if (p["avg_r"] or 0) <= 0:
        return no(f"{p['avg_r']:+.2f}R per paper trade since the last change: not proven")
    if await pool.fetchval(
        "SELECT 1 FROM jarvis_proposals WHERE kind = 'strategy_params' AND symbol = $1"
        " AND args = $2::jsonb AND status = 'rejected'"
        " AND decided_at > $3::timestamptz - make_interval(days => $4)",
        name, json.dumps(p["args"]), now, REJECT_DAYS,
    ):  # fmt: skip
        return no("you rejected this lately")
    row = await pool.fetchrow("SELECT params, paper_params FROM strategies WHERE name = $1", name)
    live = _load(row["params"])
    if differences(name, live, _load(row["paper_params"])) != p["args"]:
        return no("changed meanwhile")
    a = tuneup._saved_params(name, live)
    b = tuneup._saved_params(name, {**live, **p["args"]})
    one_min, span, start = await tuneup.load_window(pool, a.symbol, now, tuneup.DAYS)
    if span < tuneup.MIN_DAYS:
        return no("not enough candles to compare with live")
    base = await asyncio.to_thread(tuneup.measure, one_min, a, start)
    new = await asyncio.to_thread(tuneup.measure, one_min, b, start)
    r = tuneup.row(base, new)
    if not tuneup.passes(base, r):
        return no(
            f"good on paper, but the {span}-day backtest does not clearly beat live"
            f" ({r['avg_r']:+.2f}R vs {base['all']['avg_r']:+.2f}R)"
        )
    (old,) = await tuneup.check_older(pool, a.symbol, a, [b], start, now)
    if not old["ok"]:
        return no(f"good on paper and on the last {span} days, but {old['why']}")
    why = (
        f"Paper: {p['trades']} trades since {p['since']:%d %b}, {p['avg_r']:+.2f}R each after fees."
        f" Backtest, last {span} days: {r['avg_r']:+.2f}R per trade vs"
        f" {base['all']['avg_r']:+.2f}R with the live settings, better in both halves; drawdown"
        f" {r['max_dd_pct']:.1f}% vs {base['all']['max_dd_pct']:.1f}%. It also held"
        f" {old['why']}. Your risk % and contract"
        " cap stay as they are. Past results, no promise."
    )
    pid = await tuneup._propose(
        pool, bus, "strategy_params", name, p["args"],
        f"Copy to live: {p['name']}: {p['what']}", why,
        json.dumps({"base": base, "paper": r, "older": old, "trades": p["trades"],
                    "avg_r": p["avg_r"]}),
    )  # fmt: skip
    if pid is None:
        return no("another card for this strategy is waiting")
    return {"note": "proven: card sent", "proposal": pid}


def text(rows: list[dict[str, Any]]) -> str:
    """For Jarvis: how far each paper setting is from a copy-to-live card."""
    lines = [
        f"- {p['name']}: {p['what']}. {p['trades']} of {p['need']} paper trades since"
        f" {p['since']:%d %b}" + (f", {p['avg_r']:+.2f}R each" if p["avg_r"] is not None else "")
        for p in rows
    ] or ["- none: no paper strategy differs from its live settings"]
    return "Paper settings on the way to live (a card comes only when proven):\n" + "\n".join(lines)
