"""Conviction on a real database: every MEDIUM and STRONG idea is paper-traded (a market_calls
row, graded later like every alert); only STRONG goes to the phone; one per side per hour."""

from engine.analysis import conviction as C
from engine.analysis.trend import Frame, Report
from engine.common.trading.streams import ALERTS


def rep(sym, trends, funding=0.0, support=99.5):
    frames = [Frame(tf, 100.0, 100.0, 100.0, 50.0, 0.5, 0.0, t) for tf, t in trends.items()]
    return Report(sym, 100.0, frames, 0, 0, "up", support, 101.0, 1.0, "",
                  funding_pct=funding, news=[])  # fmt: skip


async def test_strong_alerts_medium_is_paper_only(pg_pool, bus):
    strong = rep("BTCUSD", {"daily": 1, "4h": 1, "1h": 1, "15m": 1})  # 7 with Claude below
    medium = rep("XAUTUSD", {"4h": 1, "1h": -1, "15m": 1}, support=50.0)  # 4
    await pg_pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop, target,"
        " agree, against, frames, confidence, why, title) VALUES ('signal.claude', 'c1',"
        " 'BTCUSD', 'BUY', 'buy', 100, 99, 102, 3, 0, 3, 'high', '', '')"
    )  # fmt: skip
    sent = await C.run(pg_pool, bus, {"BTCUSD": strong, "XAUTUSD": medium}, ALERTS)
    grades = {(c.symbol, c.side): c.grade for c in sent}
    assert grades == {("BTCUSD", "buy"): "STRONG", ("XAUTUSD", "buy"): "MEDIUM"}
    rows = await pg_pool.fetch("SELECT symbol, call, outcome FROM market_calls WHERE source = $1",
                               C.SOURCE)  # fmt: skip
    assert sorted(r["symbol"] for r in rows) == ["BTCUSD", "XAUTUSD"]  # both paper-traded
    alerts = [d for _, k, d in await bus.read(ALERTS) if k == C.SOURCE]
    assert len(alerts) == 1 and alerts[0]["symbol"] == "BTCUSD"  # only STRONG to the phone
    assert "STRONG BUY" in alerts[0]["verdict_card"] and alerts[0]["target_2r"] == 102
    # the same idea an hour later is not repeated
    again = await C.run(pg_pool, bus, {"BTCUSD": strong}, ALERTS)
    assert again == []


async def test_claude_side_read_from_market_calls(pg_pool):
    assert await C.latest_claude(pg_pool, "BTCUSD") is None
    await pg_pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop, target,"
        " agree, against, frames, confidence, why, title) VALUES ('signal.claude', 'c2', 'BTCUSD',"
        " 'SELL', 'sell', 100, 101, 98, 0, 0, 0, 'high', '', '')"
    )  # fmt: skip
    assert await C.latest_claude(pg_pool, "BTCUSD") == "sell"


async def test_conviction_runs_without_the_subscription(pg_pool, bus, monkeypatch):
    """No subscription and no key: the reviewer is off, but the conviction alerts keep firing."""
    from engine.agents.reviewer import ReviewerAgent
    from engine.analysis import trend

    async def fake_report(_pool, sym):
        return rep(sym, {"daily": 1, "4h": 1, "1h": 1, "15m": 1})

    monkeypatch.setattr(trend, "load_report", fake_report)
    from datetime import UTC, datetime

    from engine.common.config import Settings

    no_ai = Settings(anthropic_api_key="", claude_code_oauth_token="", ai_checkin_symbols="BTCUSD")
    agent = ReviewerAgent(no_ai, pg_pool, bus, client=None)
    assert agent.on is False  # no AI at all
    await agent.convictions(datetime.now(UTC))
    alerts = [d for _, k, d in await bus.read(ALERTS) if k == C.SOURCE]
    assert len(alerts) == 1 and alerts[0]["symbol"] == "BTCUSD"
    # sent, and it says that Claude did not look at it
    assert alerts[0]["review"] == "not reviewed by Claude (it is off)"
    assert alerts[0]["title"].endswith("not reviewed by Claude")
    assert "not reviewed by Claude" in alerts[0]["verdict_card"]
    saved = await pg_pool.fetchval("SELECT review FROM market_calls WHERE source = $1", C.SOURCE)
    assert saved == "not reviewed by Claude (it is off)"


async def reviewed(pg_pool, bus, monkeypatch, reply, *, fail=False, trends=None, rounds=1):
    """The reviewer agent with a fake Claude: (its calls, the alerts sent, the saved rows)."""
    from datetime import UTC, datetime, timedelta

    from engine.agents.reviewer import ReviewerAgent
    from engine.analysis import trend
    from engine.tests.integration.test_reviewer_agent import FakeClaude, settings

    async def fake_report(_pool, sym):
        return rep(sym, trends or {"daily": 1, "4h": 1, "1h": 1, "15m": 1})

    monkeypatch.setattr(trend, "load_report", fake_report)
    claude = FakeClaude(reply, fail=fail)
    agent = ReviewerAgent(settings(ai_checkin_symbols="BTCUSD"), pg_pool, bus, client=claude)
    for i in range(rounds):
        await agent.convictions(datetime.now(UTC) + timedelta(minutes=10 * i))
    alerts = [d for _, k, d in await bus.read(ALERTS) if k == C.SOURCE]
    rows = await pg_pool.fetch("SELECT * FROM market_calls WHERE source = $1", C.SOURCE)
    return claude.calls, alerts, rows


async def test_hold_keeps_the_paper_row_and_sends_nothing(pg_pool, bus, monkeypatch):
    calls, alerts, rows = await reviewed(
        pg_pool, bus, monkeypatch, {"verdict": "hold", "reason": "Too late to enter."}, rounds=3
    )
    assert alerts == []
    assert len(calls) == 1  # asked once, also when the next rounds see the same idea
    assert "STRONG BUY BTCUSD" in calls[0]["messages"][0]["content"]
    assert len(rows) == 1 and rows[0]["review"] == "hold: Too late to enter."
    assert rows[0]["call"] == "BUY" and rows[0]["outcome"] is None  # graded later like the others
    assert rows[0]["title"].endswith("held by Claude")
    from engine.jarvis import tools as T

    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "conviction_board", {})
    assert ok and "Held back by Claude (paper only): 1, 0 graded" in said
    assert "hold: Too late to enter." in said


async def test_send_goes_out_with_the_reason(pg_pool, bus, monkeypatch):
    calls, alerts, rows = await reviewed(
        pg_pool, bus, monkeypatch, {"verdict": "send", "reason": "All trends agree."}
    )
    assert len(calls) == len(alerts) == len(rows) == 1
    assert alerts[0]["review"] == rows[0]["review"] == "send: All trends agree."
    assert "send: All trends agree." in alerts[0]["verdict_card"]
    assert "not reviewed" not in alerts[0]["title"]


async def test_a_failed_review_sends_the_labelled_alert(pg_pool, bus, monkeypatch):
    _, alerts, rows = await reviewed(pg_pool, bus, monkeypatch, None, fail=True)
    assert len(alerts) == 1 and alerts[0]["review"] == "not reviewed by Claude (declined)"
    assert rows[0]["review"] == alerts[0]["review"]


async def test_medium_is_never_reviewed(pg_pool, bus, monkeypatch):
    trends = {"4h": 1, "1h": -1, "15m": -1}  # 4h (+2), level (+1), funding (+1) = 4
    calls, alerts, rows = await reviewed(
        pg_pool, bus, monkeypatch, {"verdict": "hold", "reason": "x"}, trends=trends
    )
    assert calls == [] and alerts == []
    assert len(rows) == 1 and rows[0]["review"] is None and rows[0]["confidence"] == "medium"


async def test_same_price_later_is_a_new_idea(pg_pool, bus):
    strong = {"BTCUSD": rep("BTCUSD", {"daily": 1, "4h": 1, "1h": 1, "15m": 1})}
    await C.run(pg_pool, bus, strong, ALERTS)
    await pg_pool.execute(
        "UPDATE market_calls SET created_at = created_at - interval '1 day',"
        " alert_id = 'BTCUSD:buy:100:STRONG'"
    )
    await C.run(pg_pool, bus, strong, ALERTS)
    assert await C.run(pg_pool, bus, strong, ALERTS) == []  # recorded, so not repeated
    assert await pg_pool.fetchval("SELECT count(*) FROM market_calls") == 2
