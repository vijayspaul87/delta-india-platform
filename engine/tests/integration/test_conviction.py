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
