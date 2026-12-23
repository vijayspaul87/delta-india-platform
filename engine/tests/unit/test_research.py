"""The nightly research session: spare-usage gate, the filter vocabulary, the two-half test."""

from datetime import UTC, datetime, timedelta

from engine.analysis import research as R


def rec(hour: int, r: float, day: int, group="signal.reversal", side="buy", **kw) -> R.Rec:
    ts = datetime(2026, 9, 1, hour, tzinfo=UTC) + timedelta(days=day)
    return R.Rec("calls", group, "BTCUSD", side, ts, r, **kw)


def test_spare_usage_gate():
    assert R.spare({"windows": []})[0]  # nothing seen yet
    assert R.spare({"windows": [{"name": "5h", "used": 20}, {"name": "week", "used": 40}]})[0]
    ok, why = R.spare({"windows": [{"name": "5h", "used": 55}]})
    assert not ok and "5-hour" in why
    ok, why = R.spare({"windows": [{"name": "5h", "used": 5}, {"name": "week (Opus)", "used": 71}]})
    assert not ok and "week (Opus)" in why


def test_due_window_and_night():
    assert R.due(datetime(2026, 12, 23, 20, 5, tzinfo=UTC))
    assert R.due(datetime(2026, 12, 24, 1, 30, tzinfo=UTC))  # still trying after midnight
    assert not R.due(datetime(2026, 12, 24, 2, 0, tzinfo=UTC))
    assert not R.due(datetime(2026, 12, 23, 12, 0, tzinfo=UTC))
    # after midnight it is still the same research night
    assert R.night(datetime(2026, 12, 24, 1, 0, tzinfo=UTC)) == "2026-12-23"
    assert R.night(datetime(2026, 12, 23, 21, 0, tzinfo=UTC)) == "2026-12-23"


def test_matches_vocabulary():
    r = rec(3, 2.0, 0, call="BUY", agree=3, against=1, confidence="high")
    assert R.matches(r, {"hours_utc": [1, 2, 3]})
    assert not R.matches(r, {"hours_utc": [10]})
    assert R.matches(r, {"group": ["signal.reversal"], "side": "buy", "call": "BUY"})
    assert not R.matches(r, {"side": "sell"})
    assert not R.matches(r, {"min_agree": 4})
    assert not R.matches(r, {"max_against": 0})
    assert R.matches(r, {"confidence": ["high"], "weekdays": [r.ts.weekday()]})
    assert not R.matches(r, {"symbol": "XAUTUSD"})


def recs_asia_bad() -> list[R.Rec]:
    """Asia hours (02:00) lose, US hours (15:00) mostly win, in both halves."""
    out = []
    for d in range(60):
        out.append(rec(2, -1.0, d))
        out.append(rec(15, 2.0 if d % 3 else -1.0, d))
    return out


def test_idea_that_holds_in_both_halves():
    t = R.test(recs_asia_bad(), {"data": "calls", "mode": "skip", "hours_utc": [0, 1, 2, 3]})
    assert t["verdict"] == "holds"
    assert t["kept"] == 60 and t["left"] == 60
    assert t["with"] > t["base"]
    assert len(t["halves"]) == 2 and all(h["with"] > h["base"] for h in t["halves"])
    # the same filter the other way round makes it worse
    assert R.test(recs_asia_bad(), {"data": "calls", "mode": "only",
                                    "hours_utc": [2]})["verdict"] == "fails"  # fmt: skip


def test_too_few_and_no_filter():
    recs = recs_asia_bad()
    assert R.test(recs, {"data": "calls", "mode": "skip"})["verdict"] == "no_filter"
    t = R.test(recs, {"data": "calls", "mode": "skip", "side": "buy"})  # leaves nothing
    assert t["verdict"] == "too_few"
    assert R.test(recs, {"data": "trades", "mode": "skip", "side": "buy"})["verdict"] == "too_few"


def test_only_in_one_half_is_not_holding():
    out = []
    for d in range(60):  # Asia loses only in the newer half
        out.append(rec(2, -1.0 if d >= 30 else 2.0, d))
        out.append(rec(15, 0.5, d))
    assert R.test(out, {"data": "calls", "mode": "skip", "hours_utc": [2]})["verdict"] == "fails"


def test_summary_and_text():
    s = R.summary(recs_asia_bad())
    assert "calls: 120 records" in s and "signal.reversal" in s and "Asia 00-07" in s
    assert "trades: none recorded yet" in s
    idea = {"title": "Skip Asia", "why": "thin market", "data": "calls", "mode": "skip",
            "test": {"verdict": "holds", "note": "+0.00R -> +0.50R"}}  # fmt: skip
    out = R.text({"night": "2026-12-23", "note": "1 of 1 ideas held", "ideas": [idea]})
    assert "✅ holds · Skip Asia" in out and "why: thin market" in out
    assert "No research session yet" in R.text(None)
