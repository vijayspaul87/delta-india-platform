"""Jarvis without a database: the tier table (nothing that adds risk exists), the cost of a
response, response blocks sent back unchanged, and which events deserve a thought."""

import asyncio
from types import SimpleNamespace

from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.jarvis import triggers


def test_tools_only_read_or_take_risk_away():
    assert {t.tier for t in T.TOOLS} <= set(T.TIERS) == {"read", "safe"}
    safe = {t.name for t in T.TOOLS if t.tier == "safe"}
    assert safe == {"remember", "pause_autopilot", "kill_switch"}
    words = ("order", "live", "withdraw", "risk_usd", "release", "deploy", "secret", "api_key")
    for t in T.TOOLS:
        assert not any(w in t.name for w in words), t.name
        assert t.spec()["input_schema"]["additionalProperties"] is False


def test_unknown_tool_and_errors_come_back_as_text():
    c = T.Ctx(pool=None, bus=None)
    tier, out, ok = asyncio.run(T.run_tool(c, "place_order", {}))
    assert (tier, ok) == ("none", False) and "No tool" in out
    tier, out, ok = asyncio.run(T.run_tool(c, "key_levels", {"symbol": "ETHUSD"}))
    assert tier == "read" and not ok and "unknown symbol" in out


def test_cost_per_model_including_cache():
    u = SimpleNamespace(
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_read_input_tokens=1_000_000,
        cache_creation_input_tokens=0,
    )
    assert E.cost("claude-sonnet-5-5", u) == 2.0 + 1.0 + 0.1
    assert E.cost("claude-opus-5-5", u) == 4.0 + 2.0 + 0.2
    w = SimpleNamespace(input_tokens=0, output_tokens=0, cache_creation_input_tokens=1_000_000)
    assert E.cost("claude-sonnet-5-5", w) == 2.5


def test_blocks_are_sent_back_as_received():
    think = SimpleNamespace(type="thinking", thinking="", signature="sig")
    use = SimpleNamespace(type="tool_use", id="t1", name="health", input={})
    assert E.block_json(think) == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert E.block_json(use) == {"type": "tool_use", "id": "t1", "name": "health", "input": {}}


def test_which_events_deserve_a_thought():
    assert triggers.match("jarvis.act", {"title": "x"}) is None  # never its own alerts
    assert triggers.match("watch.status", {"title": "x"}) is None
    win = {"title": "PAPER BTCUSD tp", "pnl": "12.5", "mode": "paper"}
    assert triggers.match("bot.close", win) is None  # paper wins: the reviewer covers them
    loss = triggers.match("bot.close", {"title": "AUTOPILOT PAPER BTCUSD stop: -1R", "pnl": -5})
    assert loss and loss.name == "trade_lost" and not loss.deep
    live = triggers.match("bot.close", {"title": "LIVE BTCUSD tp", "pnl": 20, "mode": "live"})
    assert live and live.name == "trade_closed_live" and live.deep
    assert triggers.match("autopilot.demote", {"title": "x"}).deep  # type: ignore[union-attr]
    assert triggers.match("news.major", {"title": "x"}) is None
    news = triggers.match("news.major", {"title": "War", "critical": True})
    assert news and not news.deep and "mm_actions" not in news.prompt
    assert triggers.model_for(live, "fast", "deep") == "deep"
