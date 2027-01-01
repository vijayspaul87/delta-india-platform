"""Jarvis without a database: the tier table (nothing that adds risk exists), the cost of a
response, response blocks sent back unchanged, and which events deserve a thought."""

import asyncio
import inspect
import re
from types import SimpleNamespace

from engine.jarvis import engine as E
from engine.jarvis import tools as T
from engine.jarvis import triggers


def test_tools_only_read_take_risk_away_tune_paper_trade_own_book_or_ask():
    assert {t.tier for t in T.TOOLS} <= set(T.TIERS) == {"read", "safe", "paper", "trade",
                                                         "propose"}  # fmt: skip
    by = {tier: {t.name for t in T.TOOLS if t.tier == tier} for tier in T.TIERS}
    assert by["safe"] == {
        "remember",
        "kill_switch",
        "suggest_build",
        "backtest_all",
        "ask_idea_desk",
        "my_position_plan",
        "tighten_my_guards",
        "pause_strategy",
        "pause_self_improvement",
        "strong_alerts_only",
        "paper_quality_only",
        "doubt_alert_kind",
    }  # backtest_all only reads candles (lab.py)
    # doubting an alert kind only ever makes its calls WAIT; trusting again is the owner's card,
    # and the tune-up never changes a strategy or places anything on its own
    assert "trusted = true" not in inspect.getsource(T.doubt_alert_kind)
    from engine.analysis import tuneup

    tsrc = inspect.getsource(tuneup)
    for w in ("order_intents", "UPDATE strategies", "INSERT INTO strategies", "trusted = true"):
        assert w not in tsrc, w
    # the paper tuner writes the paper settings and nothing else of a strategy
    from engine.analysis import papertuner

    psrc = inspect.getsource(papertuner)
    sets = re.findall(r"UPDATE strategies SET (\w+)", psrc)
    assert sets and set(sets) == {"paper_params"}
    for w in ("order_intents", "INSERT INTO strategies", "SET params", "SET state"):
        assert w not in psrc, w
    # the owner's guards: only ever stricter; plans only ON; no orders from these tools
    for fn in (T.my_position_plan, T.tighten_my_guards, T.pause_strategy):
        src = inspect.getsource(fn)
        for w in ("order_intents", "OrderIntent", "submit", "paused = false", "= false"):
            assert w not in src, (fn.__name__, w)
    assert T._tightens("bad_hours_mode", "warn", "block")
    assert not T._tightens("bad_hours_mode", "block", "warn")
    assert not T._tightens("edge_guard", "alert", "off")
    assert not T._tightens("my_trail_all", True, False)
    assert T.BY_NAME["tighten_my_guards"].schema["properties"]["bad_hours_mode"]["enum"] == [
        "warn", "block"]  # fmt: skip
    from engine.jarvis import lab

    lab_src = inspect.getsource(lab)
    for w in ("order_intents", "Execution", "UPDATE strategies", "INSERT INTO strategies"):
        assert w not in lab_src, w
    assert by["paper"] == {
        "paper_undo", "test_strategy_idea"}  # fmt: skip
    assert by["trade"] == {"take_trade"}  # its own book; live only when the owner said so
    assert by["propose"] == {"propose", "request_code_change"}
    # code changes: Jarvis only drafts; sending, merging and deploying are the owner's (API)
    code_src = inspect.getsource(T.request_code_change)
    assert "codeflow.create(" in code_src
    for w in ("send(", "merge(", "queue_deploy", "GitHub", "github"):
        assert w not in code_src, w
    words = ("order", "live", "withdraw", "risk_usd", "release", "deploy", "secret", "api_key")
    for t in T.TOOLS:
        assert not any(w in t.name for w in words), t.name
        assert t.spec()["input_schema"]["additionalProperties"] is False
    # its own trades: no mode, size or risk argument; the book's switch decides
    assert not {"mode", "size", "risk_usd"} & set(T.BY_NAME["take_trade"].schema["properties"])

    from engine.jarvis import book

    src = inspect.getsource(book)
    # its only order path: the live desk (livedesk.py: an intent through Risk -> Execution),
    # with its own origin; never a modify / cancel / close, never another strategy's trade
    for w in ("Execution(", "Action.", "CLOSE_POSITION", "MODIFY", "cancel", "withdraw"):
        assert w not in src, w
    assert "LiveDesk(pool, bus, origin=STRATEGY, actor=ACTOR)" in src
    assert 'live = st["mode"] == "live"' in src and "if live:" in src
    # only the owner turns it live: nothing in the engine writes mode = 'live'
    for mod in (book, T, E):
        assert "mode = 'live'," not in inspect.getsource(mod)
        assert "SET mode = 'live'" not in inspect.getsource(mod)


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
    loss = triggers.match("bot.close", {"title": "PAPER BTCUSD stop: -1R", "pnl": -5})
    assert loss and loss.name == "trade_lost" and not loss.deep
    live = triggers.match("bot.close", {"title": "LIVE BTCUSD tp", "pnl": 20, "mode": "live"})
    assert live and live.name == "trade_closed_live" and live.deep
    assert triggers.match("strategy.paused", {"title": "x"}).deep  # type: ignore[union-attr]
    assert triggers.match("news.major", {"title": "x"}) is None
    news = triggers.match("news.major", {"title": "War", "critical": True})
    assert news and not news.deep and "mm_actions" not in news.prompt
    assert triggers.model_for(live, "fast", "deep") == "deep"


def test_setup_and_chart_triggers():
    paper = triggers.match(
        "bot.open",
        {
            "title": "PAPER LONG 1 BTCUSD @ 50000 · OB bands",
            "symbol": "BTCUSD",
            "mode": "paper",
            "stop_loss": "49500",
        },
    )
    assert paper and paper.name == "setup_BTCUSD" and not paper.deep
    assert "pre_trade_check" in paper.prompt and "Verdict" in paper.prompt
    # bull vs bear before the verdict (the debate playbook), the verdict still parses
    assert "**Bull:**" in paper.prompt and "**Bear:**" in paper.prompt
    assert "debate playbook" in paper.prompt and "smc" in paper.prompt
    from engine.jarvis import book, tools

    assert "debate" in tools.PLAYBOOKS
    assert "smc_glossary" in tools.PLAYBOOKS
    from pathlib import Path

    words = (Path(tools.__file__).parent / "playbooks" / "smc_glossary.md").read_text()
    # the chart's ? Guide says the same words (web/src/smc.ts SMC_GUIDE)
    guide = (Path(tools.__file__).parents[2] / "web" / "src" / "smc.ts").read_text()
    for short, full in (("BOS", "break of structure"), ("CHoCH", "change of character"),
                        ("FVG", "fair value gap"), ("OB", "order block")):  # fmt: skip
        assert f"{short}, {full}" in words and f'"{short}"' in guide
        assert full.capitalize() in guide
    assert (
        book.parse_verdict("**Bull:** a\n**Bear:** b\n**Verdict:** CAUTION close call") == "CAUTION"
    )
    assert "LIVE money" not in paper.prompt and "49500" in paper.prompt
    live = triggers.match("bot.open", {"title": "LIVE SHORT 2 XAUTUSD", "symbol": "XAUTUSD",
                                       "mode": "live"})  # fmt: skip
    assert live and live.deep and "LIVE money" in live.prompt
    lvl = triggers.match("chart.level", {"title": "Gold at a strong level", "symbol": "XAUTUSD"})
    assert lvl and lvl.name == "chart_level_XAUTUSD" and "strong key level" in lvl.prompt
    assert triggers.match("chart.regime", {"title": "x", "symbol": "BTCUSD"}).name == (  # type: ignore[union-attr]
        "chart_regime_BTCUSD"
    )


def test_chart_watch_rules():
    from engine.analysis.keylevels import Level
    from engine.jarvis import watch

    assert watch.move_pct([100.0]) is None and round(watch.move_pct([100.0, 99.4]) or 0, 6) == -0.6
    strong = Level(4000, 3995, 4005, 3, 3, 3, 0)
    weak = Level(4010, 4008, 4012, 1, 3, 1, 2)
    assert watch.level_hit(4006, [strong, weak], 0.1) is strong  # zone +- 4.0
    assert watch.level_hit(4011, [weak], 0.1) is None  # weak levels never count
    assert watch.level_hit(4020, [strong], 0.1) is None


def test_learning_checks_confidence_and_verdicts():
    from engine.jarvis import learn

    assert learn.clean({"expect": "maybe"}) is None and learn.clean("x") is None
    spec = learn.clean({"expect": "loses", "symbol": "BTCUSD", "setup": "nope", "side": "sell",
                        "hour_from": 6, "hour_to": 9, "extra": 1})  # fmt: skip
    assert spec == {"expect": "loses", "strategy": "all", "symbol": "BTCUSD", "side": "sell",
                    "hour_from": 6, "hour_to": 9}  # fmt: skip
    assert "hour_from" not in learn.clean({"expect": "wins", "hour_from": 6})
    assert learn.describe(spec) == "every bot BTCUSD sells 06-09 UTC lose"
    # one saved before the autopilot was removed still means that bot
    old = {k: v for k, v in spec.items() if k != "strategy"}
    assert learn.describe(old) == "autopilot BTCUSD sells 06-09 UTC lose"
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


def test_paper_book_plan_rules_and_no_second_opinion_on_itself():
    import pytest

    from engine.jarvis import book

    assert book.plan_check("buy", 50_000, 49_500, 50_800) == (1.0, 1.6)
    assert book.plan_check("sell", 4000, 4020, 3960) == (0.5, 2.0)
    for args, why in (
        (("long", 100, 99, 102), "buy or sell"),
        (("buy", 100, 101, 102), "below the price"),
        (("sell", 100, 99, 98), "above the price"),
        (("buy", 100, 99, 99.5), "target must be above"),
        (("buy", 100, 99.95, 100.2), "keep it 0.1-5"),
        (("buy", 100, 90, 130), "keep it 0.1-5"),
        (("buy", 100, 99, 101), "need at least 1.2R"),
    ):
        with pytest.raises(book.Refused, match=why):
            book.plan_check(*args)
    assert triggers.match("bot.open", {"title": "PAPER LONG", "symbol": "BTCUSD",
                                       "strategy": "jarvis"}) is None  # fmt: skip


def test_live_book_goes_back_to_paper_on_losses():
    from engine.jarvis import book

    assert book.losing([1.0, -1.0, -1.0], 0.0) is None
    assert book.losing([2.0, -1.0, -0.5, 0.0], 0.0) == "3 live losses in a row"
    assert book.losing([1.0, -1.0], -2.1) == "-2.10R lost live today (limit -2R)"
    assert book.losing([], -1.9) is None


def test_owner_position_heads_ups_and_triggers():
    from engine.jarvis import watch

    f = watch.position_flags
    assert f(True, 100, 101, None, None) == ["nostop"]
    assert f(True, 100, 99.3, 99, 104) == []  # 70% of the way to the stop
    assert f(True, 100, 99.2, 99, 104) == ["near_stop"]
    assert f(False, 100, 100.8, 101, 96) == ["near_stop"]
    assert f(True, 100, 103.3, 99, 104) == ["near_target"]
    assert f(False, 100, 96.7, 101, 96) == ["near_target"]
    assert f(True, 100, 100.5, 100.2, None) == []  # a stop already in profit: no "near stop"
    t = triggers.match("position.opened", {"title": "Position opened: BTCUSD long 10",
                                           "symbol": "BTCUSD"})  # fmt: skip
    assert t is not None and t.name == "position_BTCUSD" and t.deep
    assert "read aloud" in t.prompt and "NO stop" in t.prompt
    t = triggers.match("position.nostop", {"title": "x", "symbol": "XAUTUSD"})
    assert t is not None and t.name == "pos_nostop_XAUTUSD" and not t.deep
    t = triggers.match("position.near_stop", {"title": "x", "symbol": "BTCUSD"})
    assert t is not None and "never advise moving the stop further away" in t.prompt


def test_new_risk_rules_only_tighten_through_jarvis():
    assert T._tightens("min_stop_pct", "0.05", 0.1)
    assert not T._tightens("min_stop_pct", "0.05", 0.01)
    assert T._tightens("min_rr", "0", 1.5) and not T._tightens("min_rr", "2", 1)
    assert T._tightens("daily_loss_at_stops", False, True)
    assert not T._tightens("daily_loss_at_stops", True, False)
    assert {"min_stop_pct", "min_rr", "daily_loss_at_stops"} <= set(T.GUARD_KEYS)
    assert T.BY_NAME["odds"].tier == "read"


def test_signal_records_are_free_brain_rules():
    """The conviction score, Claude's signals, research and tune-up answer without the AI."""
    from engine.jarvis import brain

    for q, tool in (
        ("show me the conviction board", "conviction_board"),
        ("what did the alerts learn", "alert_learning"),
        ("is self improvement on", "self_improvement"),
        ("are only strong alerts on", "phone_alerts"),
        ("no alerts today", "phone_alerts"),
        ("no paper trades today", "paper_quality"),
        ("are only quality trades on", "paper_quality"),
        ("show the trade box on btc", "trade_box"),
        ("show the scoreboard", "exit_scoreboard"),
        ("which exit is ahead", "exit_scoreboard"),
        ("how are the bots improving themselves", "self_improvement"),
        ("how many ideas were right", "alert_learning"),
        ("any strong buy signals today?", "conviction_board"),
        ("what are claude's signals", "claude_signals"),
        ("which strategy of the week", "claude_signals"),
        ("what did the nightly research find", "research_notes"),
        ("show the weekly tune-up", "strategy_tuneup"),
        ("which strategies lost on older prices", "strategy_tuneup"),
        ("what are the paper changes this week", "paper_changes"),
        ("show the paper tuner", "paper_changes"),
        ("anything in the weekly review", "paper_changes"),
        ("how is the challenge going", "challenge_board"),
        ("how is the quality book", "quality_book"),
        ("which bots are losing", "old_years"),
        ("how many lots for $1", "lot_value"),
        ("show the value of 1 lot", "lot_value"),
        ("what about the missed ideas", "missed_ideas"),
        ("show the skipped trades", "missed_ideas"),
        ("which phase are the bots in", "bot_journey"),
        ("are my bots improving", "bot_journey"),
        ("show the settings history", "bot_journey"),
        ("show my shadow account", "shadow_account"),
        ("what is the worst drop of the bots", "quality_book"),
        ("do wider stops help", "quality_book"),
        ("show me claude's ideas", "idea_desk"),
        ("morning", "morning_verdict"),
        ("daily verdict", "morning_verdict"),
        ("how did yesterday go", "morning_verdict"),
        ("सुबह", "morning_verdict"),
        ("ಬೆಳಿಗ್ಗೆ", "morning_verdict"),
        ("model status", "model_status"),
        ("which model are you using", "model_status"),
        ("मॉडल स्टेटस", "model_status"),
        ("ಯಾವ ಮಾಡೆಲ್", "model_status"),
    ):
        hit = asyncio.run(brain.match(None, q))
        assert hit is not None and hit.calls[0]["tool"] == tool, q
