from engine.common.marketdata.backfill import last_closed_start
from engine.common.marketdata.report import collapse, compare_with_rest, missing_starts


def test_missing_starts():
    assert missing_starts({60, 180}, 30, 300, 60) == [120, 240]
    assert missing_starts(set(), 60, 60, 60) == []


def test_compare_with_rest():
    rest = [
        {"time": 60, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0},
        {"time": 120, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0},
    ]
    db = {
        60: {"open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "10"},
        120: {"open": "1", "high": "2", "low": "0.5", "close": "1.6", "volume": "10"},
    }
    assert compare_with_rest(db, rest) == [120]


def test_collapse():
    assert collapse([60, 120, 180, 600], 60) == [(60, 180), (600, 600)]


def test_last_closed_start():
    assert last_closed_start("1m", 1000) == 900  # candle 900-960 closed; 960 still open
    assert last_closed_start("1h", 7200) == 3600
