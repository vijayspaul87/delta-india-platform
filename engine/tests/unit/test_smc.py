"""Smart money concepts (engine/analysis/smc.py): structure, gaps, sweeps, signals."""

import math

from engine.analysis.smc import analyse, describe, summary
from engine.strategies.ta import Bar


def _bars(seq: list[tuple[float, float, float, float]], minutes: int = 15) -> list[Bar]:
    return [Bar(i * minutes * 60, o, h, low, c, 0) for i, (o, h, low, c) in enumerate(seq)]


def _story() -> list[tuple[float, float, float, float]]:
    """Chop, a rally and a drop below the last low (structure down), a sweep, then an impulse
    through the swing high with a gap (CHoCH up), and a pullback into the gap that closes
    bullish: a buy."""
    seq = []
    for i in range(24):
        x = 100 + math.sin(i / 2)
        seq.append((x, x + 0.6, x - 0.6, x + 0.1))
    for x in [101, 102, 103, 104, 103, 102, 101, 100, 99, 98, 97.5, 98, 98.5, 99]:
        seq.append((x, x + 0.5, x - 0.5, x))
    seq += [(99.2, 100.0, 99.0, 99.8), (99.8, 106, 99.7, 105.8), (105.8, 107, 101.5, 106.5),
            (106.5, 108, 106, 107.5), (107.5, 108.5, 106.8, 108)]  # fmt: skip
    seq += [(108, 108.2, 105, 105.2), (105.2, 105.4, 102.5, 102.8), (102.8, 103.4, 101.2, 103.2)]
    seq += [(103.2, 104, 102.4, 103.8), (103.8, 105, 103.5, 104.9)]
    return seq


def _mirror(seq):
    return [(200 - o, 200 - low, 200 - h, 200 - c) for o, h, low, c in seq]


def test_break_gap_and_buy_signal():
    b = _bars(_story())
    s = analyse(b, 15)
    assert s.trend == "up"
    assert s.events[-1]["kind"] == "CHoCH" and s.events[-1]["side"] == "up"
    assert any(x["side"] == "up" for x in s.sweeps)  # the lows were swept before the rally
    assert len(s.signals) == 1
    sig = s.signals[0]
    assert sig["side"] == "buy" and sig["entry"] == 103.2
    assert sig["zone"] == {"top": 101.5, "btm": 100.0, "since": b[39].time}
    assert sig["stop"] < 100.0  # under the gap, plus a little ATR
    risk = sig["entry"] - sig["stop"]
    assert abs(sig["target_2r"] - (sig["entry"] + 2 * risk)) < 0.02
    assert sig["close_time"] == sig["time"] + 900 and sig["status"] == "idea"


def test_sell_mirrors_buy():
    s = analyse(_bars(_mirror(_story())), 15)
    assert s.trend == "down" and s.events[-1]["kind"] == "CHoCH"
    assert [x["side"] for x in s.signals] == ["sell"]
    sig = s.signals[0]
    assert sig["entry"] == 96.8 and sig["stop"] > 100.0 and sig["target_2r"] < sig["entry"]


def test_no_look_ahead_and_one_signal_per_gap():
    seq = _story()
    full = analyse(_bars(seq), 15).signals
    for n in range(10, len(seq) + 1):
        part = analyse(_bars(seq[:n]), 15).signals
        assert part == [x for x in full if x["time"] < n * 900]
    # more dips into the same gap give no second signal
    seq2 = [*seq, (104.9, 105, 101.1, 103.5), (103.5, 104, 101.0, 103.6)]
    assert len(analyse(_bars(seq2), 15).signals) == 1


def test_a_close_through_the_gap_fills_it_a_wick_does_not():
    seq = _story()[:-5]  # up to the gap, before the pullback
    wick = [*seq, (108, 108.2, 99.5, 102.0)]
    assert any(
        g.up and g.btm == 100.0 and g.filled_at is None for g in analyse(_bars(wick), 15).gaps
    )
    close = [*seq, (108, 108.2, 99.0, 99.5)]
    gaps = analyse(_bars(close), 15).gaps
    assert any(g.up and g.btm == 100.0 and g.filled_at is not None for g in gaps)
    assert not analyse(_bars(close), 15).signals  # a filled gap gives no buy


def test_summary_and_words_for_jarvis():
    d = summary(_bars(_story()), 15, 30)
    assert d["trend"] == "up" and d["range"]["zone"] in ("premium", "discount")
    assert d["signals"][-1]["side"] == "buy" and d["last_bar"] == (len(_story()) - 1) * 900
    assert any(g["side"] == "up" and g["btm"] == 100.0 for g in d["gaps"])
    t = describe(d, "BTCUSD")
    assert "structure up" in t and "CHoCH up" in t and "latest signal BUY at 103.2" in t
    # a short window drops older events but keeps the read
    short = summary(_bars(_story()), 15, 0.1)
    assert short["events"] == [] or all(
        e["time"] >= short["last_bar"] - 8640 for e in short["events"]
    )
    empty = summary([], 15, 3)
    assert empty["trend"] == "none" and empty["signals"] == []
    assert analyse(_bars(_story()[:5]), 15).signals == []
    assert "no signal" in describe(summary(_bars(_story()[:30]), 15, 30), "XAUTUSD")


def _one_minute(seq, tail: list[float]) -> list[Bar]:
    """Each 15m bar of `seq` as 15 one-minute bars (open, high, low, then the close), then one
    1m bar per price in `tail`."""
    out = []
    for i, (o, h, low, c) in enumerate(seq):
        for k in range(15):
            px = [o, h, low][k] if k < 3 else c
            out.append(Bar(i * 900 + k * 60, px, max(px, h if k == 1 else px),
                           min(px, low if k == 2 else px), px, 0))  # fmt: skip
    t = len(seq) * 900
    for j, px in enumerate(tail):
        out.append(Bar(t + j * 60, px, px + 0.05, px - 0.05, px, 0))
    return out


def test_trend_4h_known_at_the_close():
    from engine.analysis.smc import trend_4h

    up = [Bar(i * 60, 100 + i * 0.01, 100 + i * 0.01, 100 + i * 0.01, 100 + i * 0.01, 0)
          for i in range(240 * 60)]  # fmt: skip
    at = trend_4h(up, n=5)
    assert at(0) == 0  # no 4h candle has closed yet
    assert at(240 * 60 * 59) == 1  # rising: closes above the EMA
    down = [Bar(b.time, 300 - b.open, 300 - b.open, 300 - b.open, 300 - b.close, 0) for b in up]
    assert trend_4h(down, n=5)(240 * 60 * 59) == -1


def test_lab_trades_smc_signals_like_the_idea_alerts():
    from engine.jarvis import lab

    one = _one_minute(_story(), [104 + j * 0.1 for j in range(200)])  # a rally to 124
    out = lab.smc_trades(one, 0, {"taker": 0.0, "maker": 0.0})
    assert set(out) == set(lab.SMC)
    assert out["smc_15m"] and out["smc_15m"][0] > 1.9  # the buy at 103.2 reached its 2R target
    # costs count: the same trade with fees earns less
    paid = lab.smc_trades(one, 0, {"taker": 0.0005, "maker": 0.0002})["smc_15m"][0]
    assert paid < out["smc_15m"][0]


def test_smc_record_text():
    from engine.jarvis.lab import record_text

    lab = {"run": 7, "verdict": "losing", "trades": 2482, "avg_r": -0.398, "win_rate": 22,
           "pf": 0.48}  # fmt: skip
    rec = {
        "minutes": 15,
        "tested": True,
        "lab": lab,
        "paper": {"strategy": "smc_15m", "closed": 3, "open": 0, "wins": 1, "avg_r": 0.2},
    }
    t = record_text(rec)
    assert "run #7" in t and "losing, -0.40R per trade over 2482 trades" in t
    assert "Paper: 3 closed, +0.20R" in t
    assert "not in a lab run yet" in record_text({**rec, "lab": None})
    t = record_text({"minutes": 5, "tested": False, "lab": None, "paper": None})
    assert "15m, 1h and 4h" in t


def test_grade_a_debated_plan():
    from engine.jarvis.book import grade_plan

    assert grade_plan("buy", 100, 98, 104, [(101, 99, 100), (104.5, 100, 104)]) == ("target", 2.0)
    assert grade_plan("buy", 100, 98, 104, [(101, 97.5, 98)]) == ("stop", -1.0)
    assert grade_plan("buy", 100, 98, 104, [(105, 97, 100)]) == ("stop", -1.0)  # both: the stop
    assert grade_plan("sell", 100, 102, 96, [(100.5, 95.5, 96)]) == ("target", 2.0)
    assert grade_plan("buy", 100, 98, 104, [(101, 99, 100)]) is None
    assert grade_plan("buy", 100, 100, 104, []) is None
