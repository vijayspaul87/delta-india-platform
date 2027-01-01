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


# bull vs bear before the verdict (engine/jarvis/playbooks/debate.md): the setup trigger and
# the chart's Debate button (POST /jarvis/debate) ask the same way
DEBATE_ASK = (
    "Debate this trade before it plays out: follow the debate playbook (bull case, bear case,"
    " then judge) with the facts from pre_trade_check, regime, the 4h trend, key levels, smc"
    " and odds. Answer in five short lines for a phone: **Bull:** ...; **Bear:** ...;"
    " **Verdict:** AGREE / CAUTION / DISAGREE and the deciding reason; **Proves it wrong:** the"
    " price or event; **Watch:** what to look at next."
)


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


# Triggers whose answer is posted to the owner as Jarvis's view of that event (agent.post).
VERDICT = ("setup_", "chart_", "position_", "pos_")


def comments_on(kind: str, data: dict[str, Any]) -> bool:
    """Jarvis may add its view to this alert: the alert agent holds the plain message a short
    while and sends one message with the view in it (or plain, on jarvis.pass / time out)."""
    t = match(kind, data)
    return t is not None and t.name.startswith(VERDICT)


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
            " in one bot, consider pausing it (pause_strategy).",
        )
    if kind in ("strategy.paused",):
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
            " risk is still growing (pause the bot; the kill switch only for real danger)."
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
            f"{facts}\n\n{DEBATE_ASK}"
            " A bot trade just opened: its symbol, side, entry, stop and risk are above; also"
            " look at the circuit breaker and its context (trades). You cannot close it."
            + (
                " This is LIVE money: if the check is NO_GO or the circuit is halted, take risk"
                " away (pause the bot) and say so."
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
            " the regime, and open trades on this symbol. Is this a setup"
            " (bounce, break, pullback) or noise? Answer in three short lines for a phone:"
            " **Read:** what the chart says; **If:** the trigger that would make it a trade and"
            " where the stop goes; **Books:** whether an open trade or book is exposed. If it is"
            " a setup you would take now, open it in your book (take_trade) and say so."
            " Act on the books only if one is exposed to a danger its stops cannot handle.",
        )
    if kind == "position.opened":  # the agent passes only the owner's own (not a bot's)
        sym = str(data.get("symbol") or "")
        return Trigger(
            f"position_{sym}",
            True,
            f"Your position: {title}",
            f"{facts}\n\nThe OWNER just opened this position by hand (real money). Check it:"
            " positions (is a stop-loss working? a target?), pre_trade_check with its side,"
            " entry and stop if there is one, the regime, the 4h trend and the key levels near"
            " it. You cannot change it. Answer for the owner's ears, in at most four short plain"
            " sentences (it is read aloud): first your verdict (looks fine / risky / no stop),"
            " then the one thing to do or watch, with the price. If there is NO stop, say so"
            " first and suggest where it should go.",
        )
    if kind in ("position.nostop", "position.near_stop", "position.near_target"):
        sym = str(data.get("symbol") or "")
        flag = kind.split(".")[1]
        ask = {
            "nostop": "It has no stop-loss. Say where the stop should go (beyond the nearest"
            " key level / structure) and how much is at risk without one.",
            "near_stop": "The price is close to the stop. Is the reason for the trade still"
            " valid (trend, key level)? Say whether to let the stop do its job; never advise"
            " moving the stop further away.",
            "near_target": "The price is close to the target. Is there a strong level just"
            " before it, or room to run? Say whether to take it, trail the stop, or let it be.",
        }[flag]
        return Trigger(
            f"pos_{flag}_{sym}",
            False,
            f"Your position: {title}",
            f"{facts}\n\nThe owner's own position (opened by hand). {ask} Look at positions,"
            " key_levels and market first. You cannot change it. Answer for the owner's ears in"
            " at most three short plain sentences (read aloud), with the prices.",
        )
    if kind == "btc.move":  # named like gold's chart.move, so its view reaches the owner too
        return Trigger(
            f"chart_move_{data.get('symbol') or 'BTCUSD'}",
            False,
            f"Chart: {title}",
            f"{facts}\n\nBitcoin moved fast. Look at the 4h trend, the key levels, the regime and"
            " the open trades on it. Is this a setup (bounce, break, pullback) or noise? Answer"
            " in three short lines for a phone: **Read:** what the chart says; **If:** the"
            " trigger that would make it a trade and where the stop goes; **Books:** whether an"
            " open trade or book is exposed. Act only if a book is exposed to a danger its stops"
            " cannot handle.",
        )
    if kind == "news.major" and data.get("critical"):
        return Trigger(
            f"market_{kind}",
            False,
            f"Market: {title}",
            f"{facts}\n\nMajor news. Follow the scenario playbook (short:"
            " the owner reads it on a phone). Check the open trades and the bots against"
            " it and the key levels. Act only if a book is exposed to a danger it"
            " cannot handle with its stops.",
        )
    return None


def model_for(t: Trigger, fast: str, deep: str) -> str:
    return deep if t.deep else fast
