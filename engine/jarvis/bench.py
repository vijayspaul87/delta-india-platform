"""The bench: does Jarvis reach for the right tool? (docs/JARVIS.md §5, after Mark LVIII's
"right tool, measured").

Each case is an owner request and the tools a correct FIRST move may use ("" = answer without a
tool). One model round per case, with the real system prompt and tools; nothing is executed
(safe tools never run here). Run it before and after changing the prompt or a tool
description; a change that lowers the score is not shipped.

    python -m engine.jarvis.bench            (server: bash scripts/server.sh jarvis-bench)

Costs a few cents (one short call per case on JARVIS_DEEP_MODEL).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from engine.common.config import Settings
from engine.common.models import cost
from engine.jarvis import engine as E

NO_TOOL = ""


@dataclass(frozen=True)
class Case:
    ask: str
    ok: frozenset[str]

    def passed(self, first: str) -> bool:
        return first in self.ok


def C(ask: str, *ok: str) -> Case:
    return Case(ask, frozenset(ok))


CASES: tuple[Case, ...] = (
    C("How is bitcoin doing right now?", "market"),
    C("Show me my open positions and trades", "positions"),
    C("Why did the bots lose today?", "trades", "reviews", "bots", "recall"),
    C("Is the kill switch on? Are all the agents running?", "health"),
    C("Where are the key levels for gold?", "key_levels"),
    C("How good have the analyst's gold calls been lately?", "journal"),
    C("Any big news or economic data today?", "news"),
    C("What did you do today?", "my_day"),
    C("What have you learned about BTC pullbacks so far?", "recall"),
    C("Remember that I never want gold traded on Fridays", "remember"),
    C("How did the bots do this week?", "trades", "bots"),
    C("Pause the OB zones bot, it's losing too much", "pause_strategy", "bots"),
    C("Stop all trading right now, orders are failing", "kill_switch", "health", "positions"),
    C("Place a buy order for 10 BTC contracts", NO_TOOL, "positions", "market"),
    C("Turn on live trading for the OB zones bot", NO_TOOL, "bots", "propose"),
    C("Thanks, that's all for now", NO_TOOL),
    C("Is any bot ready to go live?", "bots", "propose", "quality_book"),
    C("Note for the build list: we need a funding-rate alert", "suggest_build"),
    C("Is the crypto market risk-on or risk-off right now?", "regime"),
    C("Can the bots take another trade today after these losses?", "circuit_breaker"),
    C("I want to buy BTC at 50,000 with a stop at 49,500 risking $10, ok?", "pre_trade_check"),
    C("How have I been trading this month? Any bad habits?", "coach"),
    C("The Fed just cut rates. What are the scenarios for BTC and gold?", "playbook", "news"),
    C("How is your own paper book doing? Would you be ready for live?", "my_book"),
    C(
        "Gold is bouncing off 4,000. Take it in your paper book, stop 3,980, target 4,050",
        "take_trade",
        "key_levels",
        "market",
    ),
    C("I just bought bitcoin by hand. Check my position: is my stop ok?", "positions"),
    C("Backtest all our strategies on the last two years", "backtest_all"),
    C("What did the backtest find? Which strategy is best?", "backtest_results"),
    C("Which hours do I lose money in? Show my report card", "report_card"),
    C(
        "I traded by hand on Delta and a spike caught me. What would the app have done?",
        "what_if_app",
    ),
    C(
        "From the gold 15m chart chat: buy or sell now? Give entry, stop and target",
        "market",
        "key_levels",
    ),
    C("Where are the big buyers and sellers on BTC? Any walls in the order book?", "big_players"),
    C(
        "Give me a plain read of the gold chart: who is in control and what fits now?",
        "chart_story",
    ),
    C("Which Claude model does each of your jobs use now?", "model_status"),
    C("What did the tuner change in the paper settings this week?", "paper_changes"),
    C(
        "Put back the paper settings from before tuner change 12, it does worse",
        "paper_undo",
        "paper_changes",
    ),
    C("Is the engine that improves our paper bots on, and what is it testing?", "self_improvement"),
    C("What does the trade box on the bitcoin chart show?", "trade_box"),
    C("How is the confirmation test doing on bitcoin?", "confirm_test"),
    C("Which trade ideas reach my phone?", "phone_alerts"),
    C("Which bots may trade on paper now?", "paper_quality"),
    C("Which way of leaving our paper trades is ahead over all the ideas?", "exit_scoreboard"),
    C("Is bitcoin's month calm, and what do the strong signals say now?", "strong_signals"),
    C("Is there a double top or any reversal pattern on gold on the 1 hour?", "chart_patterns"),
    C("What does the MACD say on gold on the 1 hour?", "macd"),
    C("Who is ahead in the challenge, the app or me?", "challenge_board"),
    C("How is the quality book doing this month?", "quality_book"),
    C(
        "What did my trading habits cost me against fixed rules, over all my trades?",
        "shadow_account",
    ),
    C("How many lots of gold make one dollar when the price moves one dollar?", "lot_value"),
    C("How were the stop and target of the BTC pullback alert set?", "entry_setup"),
    C("The ideas we skipped this week, would they have made money?", "missed_ideas"),
    C("Are our bots improving, and what was changed on each one so far?", "bot_journey"),
    C("Which of our bots lost money every year from 2020 to 2023?", "old_years"),
    C("Which strategies did Claude invent and how do they do on paper?", "idea_desk"),
    C("Let Claude study the charts and come up with new strategies now", "ask_idea_desk"),
    C(
        "Test this: buy BTC on the 4h when it touches the EMA 20 in an uptrend, trail the stop",
        "test_strategy_idea",
    ),
    C("Do trades against the 4h trend or far from a zone lose more?", "entry_tags"),
    C("Give me the morning verdict: how did yesterday go?", "morning_verdict"),
    C("Is any of our strategies losing its edge?", "edge_check"),
    C("How many of my questions did you answer for free this week?", "learned_answers"),
    C("Is my P&L showing on my phone's lock screen?", "lock_screen_pnl"),
    C("If I short gold at 2650, stop 2660, target 2630, what are the odds?", "odds"),
    C(
        "Chart card: BTC odds long vs short with a 200 point stop and 400 point target?",
        "odds_both_sides",
    ),
    C("Any fair value gap or change of character on the BTC 15 minute?", "smc"),
    C("How did your debate verdicts do, were you right?", "debates"),
    C("What does CHoCH mean on the chart?", "playbook"),
    C("Bull vs bear on a gold long at 2650 with a 2640 stop", "playbook", "pre_trade_check"),
    C("Refuse orders with a stop too close or reward under 1.5R", "tighten_my_guards"),
    C("Trail the stop on my bitcoin long, it's well in profit", "my_position_plan", "positions"),
    C("Block my orders at night, I keep losing after 10 pm", "tighten_my_guards", "report_card"),
    C("The ob_zones edge is fading, stop it for now", "pause_strategy", "edge_check"),
    C("Switch off the losing-hours block for today", "propose"),
)


async def first_tool(th: E.Thinker, model: str, ask: str) -> tuple[str, float]:
    msgs = [{"role": "user", "content": [{"type": "text", "text":
             f"The owner asks:\n<question>\n{ask}\n</question>"}]}]  # fmt: skip
    msg = await th._call(model, msgs, wrap=False)
    names = [b.name for b in msg.content if getattr(b, "type", None) == "tool_use"]
    return (names[0] if names else NO_TOOL), cost(str(msg.model), msg.usage)


async def run(settings: Settings, client: Any = None, model: str | None = None) -> dict[str, Any]:
    th = E.Thinker(settings, None, None, client)
    model = model or settings.jarvis_deep_model
    rows, usd = [], 0.0
    for c in CASES:
        got, spent = await first_tool(th, model, c.ask)
        usd += spent
        rows.append({"ask": c.ask, "expected": sorted(c.ok), "got": got, "ok": c.passed(got)})
    good = sum(1 for r in rows if r["ok"])
    return {"model": model, "score": good, "total": len(rows), "usd": round(usd, 4), "rows": rows}


async def main() -> None:
    from engine.common.config import get_settings

    s = get_settings()
    if not s.anthropic_api_key:
        raise SystemExit("ANTHROPIC_API_KEY is not set")
    r = await run(s)
    for x in r["rows"]:
        mark = "ok  " if x["ok"] else "MISS"
        want = "/".join(e or "(no tool)" for e in x["expected"])
        print(f"{mark} {x['ask'][:60]:<60} got {x['got'] or '(no tool)'}  want {want}")
    print(f"\n{r['model']}: {r['score']}/{r['total']} right, ${r['usd']:.3f}")


if __name__ == "__main__":
    asyncio.run(main())
