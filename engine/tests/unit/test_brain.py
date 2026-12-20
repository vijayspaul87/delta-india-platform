"""The free brain: which questions it answers without the AI, and what it learns from."""

import asyncio

from engine.jarvis import brain


def test_words_ignore_filler_symbols_and_language():
    assert brain.key("Jarvis, show me the market journal") == "journal market"
    assert brain.key("market journal for gold please") == "journal market"
    assert brain.key("ನನ್ನ ರಿಪೋರ್ಟ್ ಕಾರ್ಡ್ ತೋರಿಸು") == brain.key("show my report card")
    assert "#" in brain.words("report card for 30 days")


def test_open_questions_and_numbers_are_never_learned():
    assert brain.is_open("why is my win rate low")
    assert brain.is_open("should I buy gold now")
    assert not brain.learnable("why is the market journal wrong")
    assert not brain.learnable("market journal 30")
    assert not brain.learnable("journal")  # one word is too vague
    assert brain.learnable("show the market journal")


def test_time_machine_question_is_read_with_its_numbers():
    c = brain.odds_call("what are the odds if I buy btc at 50,000, stop 49,500, target 51,000")
    assert c == {"tool": "odds", "args": {"symbol": "BTCUSD", "side": "buy", "entry": 50000.0,
                                         "stop": 49500.0, "target": 51000.0}}  # fmt: skip
    c = brain.odds_call("chances: short gold at 2650 sl 2660 tp 2630 in 4 hours")
    assert c is not None and c["args"]["side"] == "sell" and c["args"]["hours"] == 4.0
    assert brain.odds_call("odds of gold going up") is None  # no plan: the AI


def test_built_in_rules_before_learning():
    async def go(text):
        return await brain.match(None, text)  # rules never touch the database

    hit = asyncio.run(go("show my report card"))
    assert hit is not None and hit.how == "rule" and hit.calls[0]["tool"] == "report_card"
    hit = asyncio.run(go("is the gold circuit breaker on"))
    assert hit.calls == [{"tool": "circuit_breaker", "args": {"symbol": "XAUTUSD"}}]
    assert asyncio.run(go("why is my report card so bad")) is None  # open: the AI


def test_signature_keeps_only_read_tools_with_simple_arguments():
    sig = brain.signature([{"tool": "journal", "input": {"symbol": "BTCUSD"}},
                           {"tool": "journal", "input": {"symbol": "XAUTUSD"}}])  # fmt: skip
    assert sig == ([{"tool": "journal", "args": {}, "symbol": True}], True)
    assert brain.signature([{"tool": "kill_switch", "input": {}}]) is None  # an action
    assert brain.signature([{"tool": "report_card", "input": {"days": 30}}]) is None
    assert brain.signature([]) is None
