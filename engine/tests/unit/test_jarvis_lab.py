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


FEES = {"taker": 0.0005, "maker": 0.0002, "cv": 0.001, "tick": 0.5}


def _bars(path):
    from engine.strategies.ta import Bar

    return [Bar(1_000_000 + i * 60, p, p + 1, p - 1, p) for i, p in enumerate(path)]


def _idea(t, side, entry, stop, status="confluence", **kw):
    r = abs(entry - stop)
    tgt = entry + (2 * r if side == "buy" else -2 * r)
    return {"time": t - 1800, "close_time": t, "side": side, "entry": entry, "stop": stop,
            "target_2r": tgt, "status": status, **kw}  # fmt: skip


def test_idea_trades_as_the_bot_paper_trades_them():
    # a buy at 100, stop 90, target 120: price runs to 121 (target), then a sell that is stopped
    one = _bars([100, 105, 110, 115, 121, 121, 118, 125, 125, 125])
    t0 = one[0].time
    sigs = [
        _idea(t0, "buy", 100.0, 90.0),
        _idea(t0 + 60, "buy", 105.0, 95.0),  # while the first is open: skipped
        _idea(t0 + 6 * 60, "sell", 118.0, 123.0),  # stopped at 123 (high 126 later)
        _idea(t0 + 60, "sell", 105.0, 110.0, status="failed"),  # another strategy
    ]
    rs = lab.idea_trades(one, sigs, "confluence", False, FEES)
    assert len(rs) == 2
    assert 1.98 < rs[0] < 2.0  # +2R less fees (taker in, maker at the target, GST)
    assert -1.03 < rs[1] < -1.0  # -1R less fees
    assert lab.idea_trades(one, sigs, "confluence", True, FEES) == []  # none was STRONG
    sigs[0]["strong"] = True
    assert len(lab.idea_trades(one, sigs, "confluence", True, FEES)) == 1
    # a stop and a target in one candle: the stop wins (as the bot's paper_exit)
    one = _bars([100, 100, 100])
    both = [_idea(one[0].time, "buy", 100.5, 100.0)]  # stop 100, target 101.5: low 99, high 101
    assert lab.idea_trades(one, both, "confluence", False, FEES)[0] < -1
    # +0.8R reached, then back: out at entry (break-even, as the bot), only the fees lost
    be = lab.idea_trades(_bars([100, 109, 104, 99]), [_idea(1_000_000, "buy", 100.0, 90.0)],
                         "confluence", False, FEES)  # fmt: skip
    assert len(be) == 1 and -0.03 < be[0] < 0
    # still open at the end of the data: not counted
    assert lab.idea_trades(_bars([100, 101]), [_idea(1_000_000, "buy", 100, 50)], "confluence",
                           False, FEES) == []  # fmt: skip


def test_idea_signals_replay_in_steps_without_repeats(monkeypatch):
    from engine.analysis import obsignals

    one = _bars([100.0] * (1440 * 50))
    end = one[-1].time
    calls = []

    def fake(win, minutes, days):  # what the live code would say on this window
        calls.append((win[0].time, win[-1].time, minutes, days))
        last = win[-1].time
        return {"signals": [
            _idea(last - 86400, "buy", 100.0, 99.0),  # repeated by the next window
            _idea(last - 3 * 3600, "sell", 100.0, 101.0, score=8),
        ]}  # fmt: skip

    monkeypatch.setattr(obsignals, "signals_from", fake)
    start = end - 10 * 86400
    out = lab.idea_signals(one, 7, start, step_days=5)
    assert len(calls) == 2 and all(c[2:] == (7, 6) for c in calls)
    assert all(c[1] - c[0] >= 41 * 86400 for c in calls)  # the live warm-up before each step
    assert [x["close_time"] for x in out] == sorted(x["close_time"] for x in out)
    assert len(out) == len({(x["status"], x["time"], x["side"]) for x in out}) == 4
    assert all(start <= x["close_time"] <= end + 60 for x in out)
    assert [x["strong"] for x in out if x["side"] == "sell"] == [True, True]  # 8 of 8
