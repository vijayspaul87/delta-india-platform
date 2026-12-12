"""Trend report: bias from weighted timeframes, overbought caution, range when mixed."""

import math

from engine.analysis.trend import analyze, bias_of, rsi
from engine.strategies.ta import Bar


def bars(prices: list[float]) -> list[Bar]:
    return [Bar(i * 60, p, p * 1.002, p * 0.998, p) for i, p in enumerate(prices)]


def test_rsi_bounds() -> None:
    assert rsi(list(range(1, 40))) == 100.0
    assert rsi(list(range(40, 1, -1))) < 1
    assert math.isnan(rsi([1.0, 2.0]))


def test_bias_scale() -> None:
    assert [bias_of(s, 9) for s in (9, 4, 0, -4, -9)] == [
        "strong up", "up", "neutral", "down", "strong down"]  # fmt: skip


def test_uptrend_overbought_says_wait() -> None:
    up = bars([100 * 1.004**i for i in range(150)])
    r = analyze("BTCUSD", {tf: up for tf in ("15m", "1h", "4h", "1d")})
    assert r is not None and r.bias == "strong up" and r.score == r.max_score
    assert "wait" in r.action and any("overbought" in n for n in r.notes)
    assert r.support is not None and r.resistance is not None and r.support < r.resistance


def test_downtrend_and_neutral() -> None:
    down = bars([100 * 0.999**i + (i % 7) * 0.05 for i in range(150)])
    r = analyze("ETHUSD", {"1h": down, "4h": down})
    assert r is not None and r.bias.endswith("down") and "Short bias" in r.action
    up = bars([100 * 1.001**i for i in range(150)])
    r = analyze("BTCUSD", {"1h": up, "4h": down}, funding_pct=-0.05)  # 2 up vs 3 down
    assert r is not None and r.bias == "neutral" and "range" in r.action
    assert any("shorts are crowded" in n for n in r.notes)


def test_not_enough_data() -> None:
    assert analyze("BTCUSD", {"1h": bars([1.0] * 10)}) is None
