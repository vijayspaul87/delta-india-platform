"""The backtest lab's fixed rules: verdicts, ranking and the words the owner hears."""

from engine.jarvis import lab


def test_verdict_rules():
    assert lab.verdict(29, 0.5, 3.0, 0.4, 0.6) == "too few trades"
    assert lab.verdict(40, -0.05, 0.9, 0.1, -0.2) == "losing"
    assert lab.verdict(40, 0.0, 1.0, 0.1, -0.1) == "losing"
    assert lab.verdict(40, 0.15, 1.5, 0.2, 0.1) == "promising"
    assert lab.verdict(40, 0.15, 1.5, 0.4, -0.1) == "not proven"  # one lucky half
    assert lab.verdict(40, 0.05, 1.5, 0.1, 0.0) == "not proven"  # too thin an edge
    assert lab.verdict(40, 0.15, 1.2, 0.1, 0.2) == "not proven"  # profit factor too low


def test_result_rank_summary_and_table():
    good = lab.result("ob_zones_7m", "OB zones", "BTCUSD", [1.0, -0.5, 0.8, -0.4] * 10)
    bad = lab.result("frvp_poc", "FRVP", "XAUTUSD", [-1.0, 0.5] * 20)
    few = lab.result("mtf_trend", "MTF trend", "BTCUSD", [2.0, 2.0])
    assert good["trades"] == 40 and good["verdict"] == "promising" and good["avg_r"] == 0.225
    assert bad["verdict"] == "losing" and bad["total_r"] == -10.0
    rows = lab.rank([bad, few, good])
    assert [r["strategy"] for r in rows] == ["ob_zones_7m", "mtf_trend", "frvp_poc"]
    text = lab.summary(3, "bybit", 730, rows)
    assert text.startswith("Backtest #3: 3 strategy runs on 2 years of Bybit history")
    assert "Promising (1): OB zones on BTCUSD +0.23R over 40 trades" in text
    assert "1 too few trades, 1 losing" in text and "Worst: FRVP on XAUTUSD, -10.0R" in text
    assert "FRVP: losing; 40 trades, -0.25R/trade" in lab.table(rows)
    none = lab.summary(4, "delta", 90, [])
    assert "90 days of Delta's own candles" in none and "No data" in none
    assert "Nothing passed the bar" in lab.summary(5, "bybit", 365, [bad])
