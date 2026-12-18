"""When is an event worth a thought? Rules only, no AI: most minutes cost nothing.

Each rule maps alert kinds to a trigger: a name (the cooldown key), whether it needs the deep
model, and the prompt. Jarvis's own alerts (jarvis.*) never trigger it (no loops). A trigger
fires at most once per JARVIS_COOLDOWN_MIN per name; owner questions have no cooldown.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Trigger:
    name: str
    deep: bool
    title: str
    prompt: str


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _live(data: dict[str, Any]) -> bool:
    t = str(data.get("title") or "").upper()
    return "LIVE" in t or str(data.get("mode") or "") == "live"


def _facts(kind: str, data: dict[str, Any]) -> str:
    keep = {
        k: v
        for k, v in data.items()
        if k not in ("mm_actions", "agent") and isinstance(v, (str, int, float, bool))
    }
    lines = [f"- {k}: {str(v)[:300]}" for k, v in keep.items()]
    return f"Event `{kind}`:\n" + "\n".join(lines)


def match(kind: str, data: dict[str, Any]) -> Trigger | None:
    """The trigger for one alert, or None (most alerts)."""
    if kind.startswith("jarvis."):
        return None
    title = str(data.get("title") or kind)[:200]
    facts = _facts(kind, data)
    if kind in ("bot.close", "position.closed"):
        pnl = _num(data.get("pnl") or data.get("realized_pnl") or data.get("pnl_usd"))
        if pnl is not None and pnl >= 0 and not _live(data):
            return None  # a paper win: the reviewer covers it
        return Trigger(
            "trade_closed_live" if _live(data) else "trade_lost",
            _live(data),
            f"Trade closed: {title}",
            f"{facts}\n\nA trade closed. Follow the postmortem playbook. Is this loss part of a"
            " pattern? Look at the recent trades and reviews (and recall what you learned)."
            " If the same mistake repeats, remember it as a pattern. If losses are piling up"
            " in one autopilot book, consider pausing it for a few hours.",
        )
    if kind in ("autopilot.demote", "strategy.paused"):
        return Trigger(
            "loss_streak",
            True,
            f"Losing streak: {title}",
            f"{facts}\n\nA book or strategy was stopped after losses. Check the circuit breaker"
            " and the coach review; find the common cause in its recent trades and reviews,"
            " remember it, and tell the owner what should change before it trades again.",
        )
    if kind in ("kill.auto", "liquidation.risk", "liquidation.fill", "intent.failed"):
        return Trigger(
            f"danger_{kind}",
            True,
            f"Danger: {title}",
            f"{facts}\n\nSomething dangerous happened. Check positions and health. Act only if"
            " risk is still growing (pause the autopilot; the kill switch only for real danger)."
            " Tell the owner exactly what to check.",
        )
    if kind in ("agent.down", "recon.mismatch"):
        return Trigger(
            f"ops_{kind}",
            False,
            f"Platform problem: {title}",
            f"{facts}\n\nA platform agent or the account check reports a problem. Check health"
            " and positions; say whether trading is at risk and what the owner should do.",
        )
    if kind == "bot.open":
        if data.get("strategy") == "jarvis":
            return None  # its own paper trade: no second opinion on itself
        sym = str(data.get("symbol") or "")
        live = _live(data)
        return Trigger(
            f"setup_{sym}",
            live,
            f"Setup: {title}",
            f"{facts}\n\nA bot trade just opened. Give a second opinion before it plays out:"
            " run pre_trade_check with its symbol, side, entry, stop and risk; look at the regime,"
            " the circuit breaker, the key levels and its context (trades). Answer in three short"
            " lines for a phone: **Verdict:** AGREE / CAUTION / DISAGREE and why; **Proves it"
            " wrong:** the price or event; **Watch:** what to look at next. You cannot close it."
            + (
                " This is LIVE money: if the check is NO_GO or the circuit is halted, take risk"
                " away (pause the book or hold this setup) and say so."
                if live
                else " If the same weak setup keeps being taken, remember it as a pattern."
            ),
        )
    if kind in ("chart.move", "chart.level", "chart.regime"):
        sym = str(data.get("symbol") or "")
        what = {
            "chart.move": "moved fast",
            "chart.level": "reached a strong key level",
            "chart.regime": "changed regime",
        }[kind]
        return Trigger(
            f"chart_{kind.split('.')[1]}_{sym}",
            False,
            f"Chart: {title}",
            f"{facts}\n\nThe chart watch saw {sym} {what}. Look at the 4h trend, the key levels,"
            " the regime, open trades and the autopilot book for this symbol. Is this a setup"
            " (bounce, break, pullback) or noise? Answer in three short lines for a phone:"
            " **Read:** what the chart says; **If:** the trigger that would make it a trade and"
            " where the stop goes; **Books:** whether an open trade or book is exposed. If it is"
            " a setup you would take now, open it in your paper book (paper_trade) and say so."
            " Act on the books only if one is exposed to a danger its stops cannot handle.",
        )
    if kind == "btc.move" or (kind == "news.major" and data.get("critical")):
        return Trigger(
            f"market_{kind}",
            False,
            f"Market: {title}",
            f"{facts}\n\nA big market move or major news. Follow the scenario playbook (short:"
            " the owner reads it on a phone). Check the open trades and autopilot books against"
            " it and the key levels. Act only if a book is exposed to a danger it"
            " cannot handle with its stops.",
        )
    return None


def model_for(t: Trigger, fast: str, deep: str) -> str:
    return deep if t.deep else fast
