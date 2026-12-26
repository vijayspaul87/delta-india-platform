"""How the app's own bots did on bitcoin from June 2020 to November 2023, years none of them was
tuned on (engine/scripts/old_years.py made the numbers, with default settings; no AI, fixed file),
beside whether each is trading now. Read-only: pausing stays the owner's (or Jarvis's
`pause_strategy`, which can be undone)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

from engine.common import jsonx
from engine.strategies.registry import strategy_name

FILE = Path(__file__).with_name("old_years.json")
LOSER_N, LOSER_T = 100, -2.0
SAYS = {"loser": "lost every year", "minus": "lost overall", "flat": "nothing either way",
        "plus": "earned, not proven"}  # fmt: skip


@cache
def record() -> dict[str, Any]:
    d: dict[str, Any] = jsonx.loads(FILE.read_bytes())
    return d


def verdict(r: dict[str, Any]) -> str:
    years = [avg for n, avg in r["years"].values() if n]
    if r["trades"] >= LOSER_N and r["t"] <= LOSER_T and all(a < 0 for a in years):
        return "loser"
    if r["avg_r"] <= -0.05:
        return "minus"
    return "plus" if r["avg_r"] >= 0.05 else "flat"


async def board(pool: Any) -> dict[str, Any]:
    state = {r["name"]: "off" if r["paused"] else str(r["state"]) for r in await pool.fetch(
        "SELECT name, state, paused FROM strategies")}  # fmt: skip
    state["missed_near"] = "off"  # near misses are alerts only (engine/agents/setups NOT_PAPER)
    # the autopilot is switched per symbol, on its own page
    state["autopilot"] = str(await pool.fetchval(
        "SELECT mode FROM autopilot_books WHERE symbol = 'BTCUSD'") or "off")  # fmt: skip
    rows = []
    for name, r in record()["rows"].items():
        s = state.get(name)
        on = None if s is None else s in ("paper", "live_small", "live")
        rows.append(r | {"strategy": name, "name": strategy_name(name), "verdict": verdict(r),
                         "on": on, "live": s in ("live_small", "live")})  # fmt: skip
    rows.sort(key=lambda r: -r["avg_r"])
    losers = [r["strategy"] for r in rows if r["verdict"] == "loser" and r["on"]]
    return {"made": record()["made"], "rows": rows, "losers_on": losers}


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    out = ["The bots on bitcoin, June 2020 to November 2023: years they were not tuned on, default"
           " settings, R after fees (funding left out)."]  # fmt: skip
    for r in b["rows"]:
        on = "" if r["on"] is None else "; trading now" if r["on"] else "; paused"
        years = ", ".join(f"{y} {a:+.2f}R" for y, (n, a) in r["years"].items() if n)
        out.append(f"- {r['name']} ({r['strategy']}): {SAYS[r['verdict']]}, {r['avg_r']:+.2f}R x"
                   f" {r['trades']} ({years}){on}")  # fmt: skip
    if b["losers_on"]:
        out.append(
            f"Lost every year and still trading: {', '.join(b['losers_on'])}. Pausing them"
            " (pause_strategy) only takes risk away; say so to the owner."
        )
    return "\n".join(out)
