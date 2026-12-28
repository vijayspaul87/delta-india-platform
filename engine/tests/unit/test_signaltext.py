"""Alerts in plain text: the strategy, BUY / SELL / WAIT, entry, stop and exit."""

import pytest

from engine.agents.alerts.channels import IDEA_KINDS
from engine.common import signaltext as S
from engine.common.mmformat import GREEN, alert_message

STRONG = {"symbol": "BTCUSD", "side": "buy", "verdict": {"call": "BUY"}, "entry": 87500.0,
          "stop": 86900.0, "calm": True, "exit_plan": "no target. From 88,900.0 on, keep the stop"
          " 2,000 points below the highest price.", "trail_from": 88900.0,
          "why": "4h trend agrees (+2)", "review": "send: clean trend"}  # fmt: skip


def test_strong_says_what_to_do_and_by_which_strategy():
    t = S.body("signal.strong", STRONG).split("\n")
    assert t[:4] == ["BUY BTCUSD now", "Strategy: STRONG alerts (4h, trailing) + calm month",
                     "Entry: 87,500.0", "Stop: 86,900.0 (600.0 points away)"]  # fmt: skip
    assert t[4].startswith("Exit: no target. From 88,900.0 on") and "clean trend" in t[-1]
    assert "+ calm" not in S.body("signal.strong", {**STRONG, "calm": None})
    assert "calm month" in S.body("signal.calm", STRONG)


def test_wait_says_why_and_still_gives_the_levels():
    t = S.body("signal.near", {"symbol": "XAUTUSD", "side": "sell", "entry": 4500, "stop": 4510,
                               "verdict": {"call": "WAIT", "why": "the 4h trend is against it"},
                               "target_2r": 4480, "target_4r": 4460})  # fmt: skip
    assert t == (
        "WAIT on XAUTUSD, no trade yet\nStrategy: OB zones, near miss (one rule failed)\n"
        "Why wait: the 4h trend is against it\nIf you still sell:\nEntry: 4,500.0\n"
        "Stop: 4,510.0 (10.0 points away)\nExit: take profit at 4,480.0 (2R), then 4,460.0 (4R)"
    )
    zone = S.body("signal.zone", {"symbol": "BTCUSD", "side": "buy", "why": "closed through"})
    assert zone.startswith("WAIT on BTCUSD") and "Entry" not in zone


def test_a_bots_trade_without_a_target_does_not_show_a_made_up_one():
    p = {"mode": "paper", "side": "buy", "symbol": "BTCUSD", "strategy_name": "STRONG", "entry":
         "87500", "stop_loss": "86900", "take_profit": "875000", "risk": "$50.00"}  # fmt: skip
    t = S.body("bot.open", p)
    assert t.startswith("PAPER BUY BTCUSD (no real money)\nStrategy: STRONG")
    assert "Exit: no target, the stop follows the price" in t and "875" not in t.split("Stop")[1]
    card = alert_message("important", "bot.open", "t", "", p)["attachments"][0]["text"]
    assert "875,000" not in card and "the stop follows the price" in card
    assert "take profit at 88,000.0" in S.body("bot.open", {**p, "take_profit": "88000"})
    close = S.body("bot.close", {**p, "exit": "89000", "result": "trail", "pnl": "+12.5"})
    assert "Exit: 89,000.0 (trail)" in close and "Result: +12.5 USD after fees" in close


def test_every_signal_kind_has_a_strategy_and_other_alerts_are_left_alone():
    assert {k for k in IDEA_KINDS if k != "signal.result"} | {"signal.ob"} == set(S.STRATEGY)
    assert S.body("kill.auto", {"symbol": "BTCUSD"}) is None
    assert S.body("signal.result", {"symbol": "BTCUSD"}) is None


@pytest.mark.parametrize("kind", ["signal.strong", "signal.calm"])
def test_the_card_has_the_same(kind):
    a = alert_message("important", kind, "title", "", {**STRONG, "verdict_card": "### BUY"})
    a = a["attachments"][0]
    assert a["color"] == GREEN and "**Strategy:** STRONG" in a["text"]
    assert "**BUY now**" in a["text"] and "the stop follows from | 88,900.0" in a["text"]
