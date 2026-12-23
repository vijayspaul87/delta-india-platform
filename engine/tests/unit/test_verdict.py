"""The alerts' clear call (engine/analysis/verdict.py): BUY / SELL when the timeframes agree,
WAIT when a big one is against, too few agree or the 1h RSI is stretched; the card's table;
grading on candles; the track record line."""

from datetime import UTC, datetime, timedelta

from engine.analysis import verdict
from engine.analysis.trend import Frame, Report


def frame(tf: str, trend: int, rsi: float = 55.0) -> Frame:
    e20, e50 = (99.0, 98.0) if trend > 0 else (101.0, 102.0) if trend < 0 else (100.5, 99.5)
    return Frame(tf, 100.0, e20, e50, rsi, 0.5, 1.0, trend)


def report(*trends: int, rsi_1h: float = 55.0) -> Report:
    tfs = ["15m", "1h", "4h", "1d"]
    frames = [
        frame(tf, t, rsi_1h if tf == "1h" else 55.0) for tf, t in zip(tfs, trends, strict=True)
    ]
    return Report("BTCUSD", 100.0, frames, 0, 9, "up", None, None, None, "")


def test_the_call() -> None:
    v = verdict.make(report(1, 1, 1, 1), "buy")
    assert v and v["call"] == "BUY" and v["confidence"] == "high" and v["agree"] == 4
    v = verdict.make(report(1, 1, 1, 0), "buy")
    assert v and v["call"] == "BUY" and v["confidence"] == "medium"
    v = verdict.make(report(-1, -1, -1, -1), "sell")
    assert v and v["call"] == "SELL"
    # the 4h against: WAIT, whatever the small frames say
    v = verdict.make(report(1, 1, -1, 0), "buy")
    assert v and v["call"] == "WAIT" and v["why"] == "the 4h trend is against it"
    v = verdict.make(report(1, 1, -1, -1), "buy")
    assert v and v["why"] == "the 4h and 1d trend are against it"
    # half or fewer agree: WAIT
    v = verdict.make(report(1, 1, 0, 0), "buy")
    assert v and v["call"] == "WAIT" and v["why"] == "only 2 of 4 timeframes agree"
    # stretched the wrong way: WAIT
    v = verdict.make(report(1, 1, 1, 1, rsi_1h=74), "buy")
    assert v and v["call"] == "WAIT" and "overbought" in v["why"]
    v = verdict.make(report(-1, -1, -1, -1, rsi_1h=25), "sell")
    assert v and v["call"] == "WAIT" and "oversold" in v["why"]
    assert verdict.make(None, "buy") is None


def test_the_card() -> None:
    v = verdict.make(report(1, 1, 1, 0), "buy")
    assert v
    assert verdict.title_prefix(v) == "🟢 BUY 3/4 · "
    c = verdict.card(v, "Track record: 7 of 11 ...")
    assert c.startswith("### 🟢 **BUY** 🟢 · 3 of 4 timeframes agree · ★★☆ medium confidence")
    assert "| | 15m | 1h | 4h | 1d |" in c
    assert "| Trend | 🟩 ▲ up | 🟩 ▲ up | 🟩 ▲ up | ⬜ ▬ mixed |" in c
    assert "| vs EMA 20/50 | above | above | above | between |" in c
    assert c.endswith(":bar_chart: Track record: 7 of 11 ...")
    w = verdict.make(report(1, 1, -1, 0), "buy")
    assert w
    assert verdict.card(w).startswith(
        "### ⏸️ **WAIT** ⏸️ · 2 of 4 timeframes agree (a BUY idea): the 4h trend is against it"
    )


def bar(ts: datetime, hi: float, lo: float, close: float) -> dict:
    return {"ts": ts, "high": hi, "low": lo, "close": close}


def test_grading_on_candles() -> None:
    t = datetime(2026, 12, 1, tzinfo=UTC)
    bars = [bar(t, 101, 99, 100), bar(t + timedelta(minutes=1), 104.5, 100, 104)]
    assert verdict.outcome("buy", 98, 104, bars) == ("target", None)
    assert verdict.outcome("buy", 99.5, 104, bars) == ("stop", None)  # stop first
    assert verdict.outcome("sell", 104, 96, bars) == ("stop", None)
    out, move = verdict.outcome("buy", 90, 110, bars)
    assert out == "time" and move == 4.0
    assert verdict.outcome("buy", 90, 110, []) == ("no_data", None)


def test_track_record_line() -> None:
    rows = [
        {"source": "signal.ob", "kind": "follow", "graded": 11, "target": 7, "stop": 3, "open": 2},
        {"source": "signal.ob", "kind": "wait", "graded": 6, "target": 1, "stop": 4, "open": 0},
        {"source": "signal.frvp", "kind": "follow", "graded": 2, "target": 1, "stop": 1,
         "open": 0},
    ]  # fmt: skip
    assert verdict.record_line(rows, "signal.ob", "BUY") == (
        "Track record: 7 of 11 of these calls reached 2R before the stop (64%), 3 hit the stop"
    )
    assert "the idea hit the stop 4 times (waiting was right)" in verdict.record_line(
        rows, "signal.ob", "WAIT"
    )
    assert verdict.record_line(rows, "signal.frvp", "SELL") == (
        "Track record: 2 graded so far (shown from 5)"
    )
    assert verdict.record_line([], "signal.near", "BUY").startswith("Track record: 0 graded")
    text = verdict.scorecard_text(rows)
    assert "signal.ob FOLLOW: 11 graded, 64% reached 2R, 3 stopped, 2 open" in text
    assert verdict.scorecard_text([]).startswith("No graded calls yet")
