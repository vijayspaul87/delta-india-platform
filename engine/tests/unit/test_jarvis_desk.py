"""The desk's pure parts (adapted from claude-trading-skills): regime components and zones,
weight sharing when inputs are missing, the circuit breaker's rules, the gate's decision."""

from datetime import UTC, datetime, timedelta

from engine.jarvis import desk
from engine.jarvis import tools as T


def test_trend_structure_and_slope():
    up = [100 + i * 0.5 for i in range(260)]
    p = desk.trend_part(up)
    assert p.score == 100 and "bull stack" in p.signal and "rising" in p.signal
    down = [300 - i * 0.5 for i in range(260)]
    p = desk.trend_part(down)
    assert p.score == 5 and "bear stack" in p.signal
    assert desk.trend_part(up[:100]).score is None


def test_funding_bands_are_contrarian_at_extremes():
    assert desk.funding_part(-0.02).score == 80
    assert desk.funding_part(0.005).score == 75
    assert desk.funding_part(0.05).score == 30 and "crowded" in desk.funding_part(0.05).signal
    assert desk.funding_part(0.2).score == 10
    assert desk.funding_part(None).score is None


def test_drawdown_momentum_and_combined_zone():
    closes = [100.0] * 300 + [100 * 1.004**i for i in range(65)]
    dv = desk.drawdown_vol_part(closes)
    assert dv.score is not None and "below the 1-year high" in dv.signal
    mo = desk.momentum_part(closes)
    assert mo.score == 70 and "+12.7% in 30 days" in mo.signal
    r = desk.combine("BTCUSD", [desk.trend_part(closes), dv, desk.funding_part(0.0), mo], 365)
    assert r.zone in ("RISK_ON", "NEUTRAL") and r.score is not None
    assert "BTCUSD regime" in r.text() and r.to_dict()["parts"][0]["name"] == "trend"
    # only momentum known: too little of the model -> UNKNOWN
    thin = desk.combine("X", [desk.trend_part([]), desk.funding_part(None), mo], 40)
    assert thin.zone == "UNKNOWN" and thin.score is None
    assert desk.zone(85) == "RISK_ON" and desk.zone(40) == "NEUTRAL" and desk.zone(39) == "RISK_OFF"


def test_circuit_breaker_rules():
    now = datetime(2026, 12, 18, 15, tzinfo=UTC)  # a Friday
    assert desk.evaluate_circuit([], now).state == "TRADING_ALLOWED"
    three = [(now - timedelta(hours=h), -1.0) for h in (3, 2, 1)]
    cb = desk.evaluate_circuit(three, now)
    assert cb.state == "HALTED" and {r["rule"] for r in cb.rules} == {"daily_loss", "losing_streak"}
    assert cb.rules[0]["until"] == datetime(2026, 12, 19, tzinfo=UTC)
    # yesterday's 3 losses: no daily halt today, but the streak cooldown runs 12 h
    y = [(now - timedelta(hours=h), -1.0) for h in (20, 18, 10)]
    cb = desk.evaluate_circuit(y, now)
    assert cb.state == "COOLDOWN" and cb.streak == 3
    assert desk.evaluate_circuit([*y, (now - timedelta(hours=1), 0.5)], now).state == (
        "TRADING_ALLOWED"
    )
    week = [(now - timedelta(days=d), -2.1) for d in (4, 3, 2)]
    assert "weekly_drawdown" in {r["rule"] for r in desk.evaluate_circuit(week, now).rules}
    assert "Circuit breaker (all): HALTED" in desk.evaluate_circuit(three, now).text()


def test_gate_decision_order_and_desk_tools_are_read_only():
    assert desk.decide([{"result": "pass"}, {"result": "review"}]) == "REVIEW_REQUIRED"
    assert desk.decide([{"result": "review"}, {"result": "block"}]) == "NO_GO"
    assert desk.decide([{"result": "pass"}]) == "GO"
    for name in ("regime", "circuit_breaker", "pre_trade_check", "coach", "playbook"):
        assert T.BY_NAME[name].tier == "read"
