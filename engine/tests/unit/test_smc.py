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
