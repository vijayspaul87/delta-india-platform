"""Quality trades only, on paper (owner, 2027-01-02: "let only trade the best").

While it is on (the default) only BEST may open a new paper trade: the strategies that earned after
fees on the old prices (2020-23) and on the new ones, both (docs/strategies/strong_4h.md,
tuning_2020_2026.md). Neither is proven. Not in it, and why:
- ob_zones_7m made nothing on 2020-23; ob_bands lost a little on newer prices it was not tuned on;
- conviction_calm takes the same trades as STRONG, so one loss would count twice;
- Claude's ideas and Jarvis's own trades have no result on old prices to rest on.

Confluence with room also waits while STRONG or itself is in that symbol, and one that falls further
than bad luck explains (worstdrop.py) stops. Every signal held back is logged and scored later like
any other guard's (entry_blocks), so the record shows whether this helped. Open trades keep their
stops. Live is never read or changed here."""

from __future__ import annotations

from typing import Any

from engine.strategies.registry import CONVICTION_STRATEGY, WIDE_STRATEGY, strategy_name

BEST = (CONVICTION_STRATEGY, WIDE_STRATEGY)
GUARD = "quality only"  # entry_blocks.guard


async def enabled(pool: Any) -> bool:
    return bool(await pool.fetchval("SELECT on_ FROM paper_quality WHERE id = 1"))


async def block(pool: Any, strategy: str, symbol: str | None = None) -> str | None:
    """Why this strategy may not open a paper trade now, or None."""
    if not await enabled(pool):
        return None
    if strategy not in BEST:
        return f"{GUARD}: only {' and '.join(strategy_name(s) for s in BEST)} trade on paper now"
    from engine.analysis import qualitybook

    check = await qualitybook.drop_check(pool, strategy)
    if check and check["verdict"] == "broken":
        return f"{GUARD}: {strategy_name(strategy)} fell further than bad luck explains"
    if strategy != CONVICTION_STRATEGY and symbol and await pool.fetchval(
        "SELECT 1 FROM bot_trades WHERE mode = 'paper' AND symbol = $1 AND closed_at IS NULL"
        " AND strategy = ANY($2::text[]) LIMIT 1",
        symbol, list(BEST),
    ):  # fmt: skip
        return f"{GUARD}: one trade at a time on {symbol}"
    return None


async def switch(pool: Any, on: bool, actor: str) -> bool:
    """On or off; False when it was that already."""
    return bool(await pool.fetchval(
        "UPDATE paper_quality SET on_ = $1, changed_at = now(), changed_by = $2"
        " WHERE id = 1 AND on_ <> $1 RETURNING 1",
        on, actor,
    ))  # fmt: skip


async def propose_off(pool: Any, bus: Any, why: str) -> int | None:
    """Jarvis's card: only the owner's approval lets every paper bot trade again."""
    from engine.analysis.tuneup import _propose

    title = "Let every paper bot trade again, not only the best two"
    return await _propose(pool, bus, "paper_all", "paper", {"on": False}, title, why, why)


async def board(pool: Any) -> dict[str, Any]:
    """The switch, who may trade, and what it held back since it was switched on."""
    sw = await pool.fetchrow("SELECT * FROM paper_quality WHERE id = 1")
    held = await pool.fetch(
        "SELECT strategy, count(*) AS n, count(*) FILTER (WHERE outcome = 'sl') AS saved,"
        " count(*) FILTER (WHERE outcome = 'tp') AS missed FROM entry_blocks"
        " WHERE guard = $1 AND ts >= $2 GROUP BY strategy ORDER BY n DESC, strategy",
        GUARD, sw["changed_at"],
    )  # fmt: skip
    return {
        "on": bool(sw["on_"]),
        "changed_at": sw["changed_at"].isoformat(),
        "changed_by": sw["changed_by"],
        "best": [{"strategy": s, "name": strategy_name(s)} for s in BEST],
        "held": [{"strategy": r["strategy"], "name": strategy_name(r["strategy"]),
                  "n": int(r["n"]), "saved": int(r["saved"]), "missed": int(r["missed"])}
                 for r in held],
    }  # fmt: skip


def text(b: dict[str, Any]) -> str:
    names = " and ".join(x["name"] for x in b["best"])
    if not b["on"]:
        return "Quality trades only (paper): OFF. Every paper bot may trade."
    out = [f"Quality trades only (paper): ON. Only {names} open paper trades: both earned on old"
           " and new prices, neither is proven. Expect one or two trades a week. Live is not"
           " touched."]  # fmt: skip
    for h in b["held"]:
        out.append(f"- held back: {h['name']} {h['n']} ({h['saved']} would have hit the stop,"
                   f" {h['missed']} the target, the rest not decided)")  # fmt: skip
    return "\n".join(out)
