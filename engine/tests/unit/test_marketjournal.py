"""Market journal calls are graded from the candles without AI: hit, miss, ran out of time,
ranges, and levels on the wrong side of the price."""

from datetime import UTC, datetime, timedelta

from engine.analysis.marketjournal import check_levels, grade, scorecard_text

T0 = datetime(2026, 12, 18, 10, tzinfo=UTC)


def bars(*hl):
    return [
        {"ts": T0 + timedelta(minutes=i), "high": h, "low": lo, "close": (h + lo) / 2}
        for i, (h, lo) in enumerate(hl)
    ]


def test_levels_must_sit_on_the_right_side_of_the_price():
    assert check_levels("up", 100, 110, 95)
    assert not check_levels("up", 100, 95, 90)
    assert check_levels("down", 100, 90, 105)
    assert not check_levels("down", 100, 105, 110)
    assert check_levels("range", 100, 104, 96) and check_levels("range", 100, 96, 104)
    assert not check_levels("range", 100, 104, 101)


def test_up_and_down_calls():
    assert grade("up", 110, 95, 100, bars((103, 99), (111, 104)))[0] == "hit"
    assert grade("up", 110, 95, 100, bars((103, 94), (111, 104)))[0] == "miss"
    # the same minute through both levels: counted as a miss (the order is unknown)
    assert grade("up", 110, 95, 100, bars((111, 94)))[0] == "miss"
    out, move, note = grade("up", 110, 95, 100, bars((103, 99), (104, 100)))
    assert out == "time" and move == 2.0 and "+2.00%" in note
    out, move, _ = grade("down", 90, 105, 100, bars((101, 97), (99, 95)))
    assert out == "time" and move == 3.0
    assert grade("down", 90, 105, 100, bars((101, 89)))[0] == "hit"
    assert grade("up", 110, 95, 100, [])[0] == "no_data"


def test_range_calls():
    assert grade("range", 104, 96, 100, bars((103, 97), (102, 98)))[0] == "hit"
    out, _, note = grade("range", 104, 96, 100, bars((103, 97), (105, 99)))
    assert out == "miss" and "above" in note


def test_scorecard_text_in_plain_words():
    sc = {"days": 14, "calls": 10, "hit": 5, "miss": 3, "time": 2, "hit_rate": 0.625,
          "by_bias": {"up": {"calls": 6, "hit_rate": 0.75}}, "by_confidence": {},
          "by_trend": {"against the 4h trend": {"calls": 3, "hit_rate": 0.0}}}  # fmt: skip
    t = scorecard_text(sc, "BTCUSD")
    assert "10 graded calls, 5 hit, 3 missed, 2 ran out of time; hit rate 62%" in t
    assert "up 75% of 6" in t and "against the 4h trend 0% of 3" in t
    assert "no graded calls yet" in scorecard_text({"days": 14, "calls": 0})


def test_check_ins_run_on_sonnet_by_default_and_reviews_stay_on_opus():
    from engine.common.config import Settings

    s = Settings(_env_file=None)
    assert s.ai_checkin_model == "claude-sonnet-5-5"
    assert s.ai_model == "claude-opus-5-5"
