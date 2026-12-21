"""Quick answers: which questions are plain facts (no AI) and which still go to the AI."""

import pytest

from engine.jarvis.quick import Quick, match


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("what's the price of the BTC now", Quick("price", "BTCUSD")),
        ("Jarvis, gold price?", Quick("price", "XAUTUSD")),
        ("how much is bitcoin", Quick("price", "BTCUSD")),
        ("bitcoin?", Quick("price", "BTCUSD")),
        ("gold now", Quick("price", "XAUTUSD")),
        ("prices", Quick("price", None)),
        ("are you awake", Quick("awake")),
        ("hello", Quick("awake")),
        ("can you hear me?", Quick("awake")),
        ("what time is it", Quick("time")),
        ("my positions", Quick("positions")),
        ("do I have any open positions", Quick("positions")),
        ("show open orders", Quick("orders")),
        ("today's P&L", Quick("pnl")),
        ("what is my balance", Quick("pnl")),
        ("how much did I make today", Quick("pnl")),
        ("how did the bots do today", Quick("trades")),
        ("win rate", Quick("trades")),
        ("is the autopilot running", Quick("autopilot")),
        ("btc key levels", Quick("levels", "BTCUSD")),
        ("where is support for gold", Quick("levels", "XAUTUSD")),
        ("any news?", Quick("news")),
        ("is there any fed event", Quick("news")),
        ("what's the btc trend", Quick("trend", "BTCUSD")),
        # the chart's story (engine/analysis/story.py): free, rules only
        ("what is happening", Quick("story")),
        ("what's happening on the gold chart", Quick("story", "XAUTUSD")),
        ("what's going on with bitcoin", Quick("story", "BTCUSD")),
        ("read the chart", Quick("story")),
        ("what is happening with my orders", Quick("orders")),
        ("is the kill switch on", Quick("kill")),
        ("how much have you spent today", Quick("budget")),
        ("is everything running", Quick("health")),
        ("Why no BTC trades today?", Quick("why_no_trades", "BTCUSD")),
        ("why aren't we trading gold", Quick("why_no_trades", "XAUTUSD")),
    ],
)
def test_plain_facts_are_quick(text, want):
    assert match(text) == want


@pytest.mark.parametrize(
    "text",
    [
        "should I buy btc now",
        "buy btc",
        "explain the gold move today",
        "what do you think about bitcoin",
        "why did gold drop",
        "think: what's the btc price",  # "think" always asks the AI
        "ask ai gold price",
        "suggest a better strategy for gold",
        "is it a good time to go long on btc",
        "how can we improve the autopilot",
        "सोना खरीदूँ क्या",  # Hindi: buying is a view for the AI (it answers in Hindi)
        "hello there, can you check something long for me about the market and tell me"
        " if this is a good idea",
        "",
    ],
)
def test_views_and_long_questions_go_to_the_ai(text):
    assert match(text) is None


def test_wake_word_alone_is_free():
    for t in [
        "Jarvis",
        "hey Jarvis",
        "Jarvis?",
        "hi jarvis",
        "jarvis jarvis",
        "ok jarvis",
        "hello Jarvis",
        "Jervis",
    ]:
        assert match(t) == Quick("awake", None), t
    assert match("Jarvis why did gold fall") is None


def test_misheard_short_noise_is_free_but_follow_ups_go_to_the_ai():
    assert match("Sel Karen") == Quick("unclear", None)
    assert match("Jarvis blorp") == Quick("unclear", None)
    for t in ("yes", "why", "do it", "go ahead", "think gold", "explain more", "retest btc"):
        assert match(t) is None or match(t).kind != "unclear", t
    assert match("show me the locks why sound was not played") is None
    assert match("btc price") == Quick("price", "BTCUSD")


def test_the_wake_word_monkey_alone_is_free_and_stripped():
    assert match("Monkey") == Quick("awake", None)
    assert match("hey monkey") == Quick("awake", None)
    assert match("monkey btc price") == Quick("price", "BTCUSD")
