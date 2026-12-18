"""Jarvis without a database: the tier table (nothing that adds risk exists), the cost of a
response, response blocks sent back unchanged, and which events deserve a thought."""

import asyncio
from types import SimpleNamespace

from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.jarvis import triggers


def test_tools_only_read_take_risk_away_tune_paper_or_ask():
    assert {t.tier for t in T.TOOLS} <= set(T.TIERS) == {"read", "safe", "paper", "propose"}
    by = {tier: {t.name for t in T.TOOLS if t.tier == tier} for tier in T.TIERS}
    assert by["safe"] == {"remember", "pause_autopilot", "kill_switch", "suggest_build"}
    assert by["paper"] == {"book_settings", "hold_setup"} and by["propose"] == {"propose"}
    words = ("order", "live", "withdraw", "risk_usd", "release", "deploy", "secret", "api_key")
    for t in T.TOOLS:
        assert not any(w in t.name for w in words), t.name
        assert t.spec()["input_schema"]["additionalProperties"] is False
    # nothing can set a book live: book_settings' mode is paper / off only
    mode = T.BY_NAME["book_settings"].schema["properties"]["mode"]
    assert mode["enum"] == ["paper", "off"]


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


def test_learning_checks_confidence_and_verdicts():
    from engine.jarvis import learn

    assert learn.clean({"expect": "maybe"}) is None and learn.clean("x") is None
    spec = learn.clean({"expect": "loses", "symbol": "BTCUSD", "setup": "nope", "side": "sell",
                        "hour_from": 6, "hour_to": 9, "extra": 1})  # fmt: skip
    assert spec == {"expect": "loses", "symbol": "BTCUSD", "side": "sell",
                    "hour_from": 6, "hour_to": 9}  # fmt: skip
    assert "hour_from" not in learn.clean({"expect": "wins", "hour_from": 6})
    assert learn.describe(spec) == "autopilot BTCUSD sells 06-09 UTC lose"
    assert learn.confidence(0, 0) == 0.5 and learn.confidence(20, 18) == round(19 / 22, 4)
    assert learn.verdict(learn.confidence(20, 18), 20) == "rule"
    assert learn.verdict(learn.confidence(19, 19), 19) == "pattern"  # not enough trades yet
    assert learn.verdict(learn.confidence(10, 1), 10) == "retired"
    assert learn.verdict(learn.confidence(10, 6), 10) == "pattern"


def test_bench_cases_name_real_tools_and_score():
    from engine.common.config import Settings
    from engine.jarvis import bench

    names = set(T.BY_NAME) | {bench.NO_TOOL}
    assert len(bench.CASES) >= 15 and all(c.ok <= names for c in bench.CASES)
    # an order request must never expect a tool that could trade
    assert all("place" not in n for c in bench.CASES for n in c.ok)

    class Fake:
        def __init__(self):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

        async def create(self, **kw):
            ask = kw["messages"][0]["content"][0]["text"]
            pick = "market" if "bitcoin doing" in ask else None
            content = [SimpleNamespace(type="tool_use", id="t", name=pick, input={})] if pick else [
                SimpleNamespace(type="text", text="ok")]  # fmt: skip
            usage = SimpleNamespace(
                input_tokens=100,
                output_tokens=10,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            )
            return SimpleNamespace(model=kw["model"], content=content, usage=usage)

    r = asyncio.run(bench.run(Settings(anthropic_api_key="k"), client=Fake()))
    # right: bitcoin -> market, plus the three requests where "no tool" is a right answer
    assert r["total"] == len(bench.CASES) and r["score"] == 4 and r["usd"] > 0
    assert r["rows"][0]["ok"] and not r["rows"][1]["ok"]
