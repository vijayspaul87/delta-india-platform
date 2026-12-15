"""Economic calendar: feed parsing, alert stages, BTC move maths, Mattermost cards."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.agents.news.calendar import (
    Event,
    btc_move,
    due_stages,
    parse_calendar,
    stage_alert,
)
from engine.common.mmformat import alert_message

FEED = b"""[
 {"title":"CPI m/m","country":"USD","date":"2026-12-15T08:30:00-05:00","impact":"High",
  "forecast":"0.3%","previous":"0.2%"},
 {"title":"Unemployment Claims","country":"USD","date":"2026-12-17T08:30:00-05:00",
  "impact":"Medium","forecast":"220K","previous":"215K"},
 {"title":"Crude Oil Inventories","country":"USD","date":"2026-12-16T10:30:00-05:00",
  "impact":"Medium","forecast":"","previous":"-1.2M"},
 {"title":"Bank Holiday","country":"USD","date":"2026-12-25T00:00:00-05:00","impact":"Holiday"},
 {"title":"ECB Rate","country":"EUR","date":"2026-12-17T08:15:00-05:00","impact":"High"},
 {"title":"Bad date","country":"USD","date":"soon","impact":"High"},
 "junk"
]"""


def test_parse_keeps_high_and_key_us_events() -> None:
    ev = parse_calendar(FEED)
    assert [e.title for e in ev] == ["CPI m/m", "Unemployment Claims"]
    assert ev[0].at == datetime(2026, 12, 15, 13, 30, tzinfo=UTC)
    assert (ev[0].forecast, ev[0].previous) == ("0.3%", "0.2%")
    assert ev[0].id != ev[1].id and len(ev[0].id) == 20
    assert parse_calendar(b"not json") == [] and parse_calendar(b"{}") == []
    assert [e.title for e in parse_calendar(FEED, ("USD", "EUR"))][-1] == "ECB Rate"


def test_stages_once_and_fresh_only() -> None:
    at = datetime(2026, 12, 15, 13, 30, tzinfo=UTC)
    assert due_stages(at, at - timedelta(minutes=31), []) == []
    assert due_stages(at, at - timedelta(minutes=30), []) == ["30m"]
    assert due_stages(at, at - timedelta(minutes=29), ["30m"]) == []
    assert due_stages(at, at - timedelta(minutes=4), ["30m"]) == ["5m"]
    assert due_stages(at, at, ["30m", "5m"]) == ["now"]
    # late start: only the latest stage, never three at once
    assert due_stages(at, at + timedelta(seconds=30), []) == ["now"]
    assert due_stages(at, at + timedelta(minutes=11), []) == []


def test_stage_alert_and_card() -> None:
    at = datetime(2026, 12, 15, 13, 30, tzinfo=UTC)
    evs = [Event("CPI m/m", "USD", at, "High", "0.3%", "0.2%"),
           Event("Core CPI m/m", "USD", at, "High", "0.3%", "0.3%")]  # fmt: skip
    a = stage_alert("5m", evs)
    assert a["title"] == "US CPI m/m, Core CPI m/m in 5 min (13:30 UTC / 19:00 IST)"
    assert "CPI m/m: forecast 0.3% · previous 0.2%" in a["events"]
    assert a["impact"] == "High" and a["agent"].endswith(":5m")
    msg = alert_message("important", "econ.event", a["title"], "", a)
    att = msg["attachments"][0]
    assert ":calendar:" in att["title"] and "Core CPI" in att["text"]
    assert att["title_link"] == "https://www.forexfactory.com/calendar?day=dec15.2026"


def test_btc_move() -> None:
    assert btc_move([Decimal(100), Decimal("100.5")], 1.0) is None
    assert btc_move([Decimal(100), Decimal(99)], 1.0) == -1.0
    assert btc_move([Decimal(100)], 1.0) is None
    msg = alert_message("important", "btc.move", "BTC up", "", {"change_pct": 1.4, "price": "1"})
    assert (
        msg["attachments"][0]["color"]
        != alert_message("important", "btc.move", "BTC down", "", {"change_pct": -1.4})[
            "attachments"
        ][0]["color"]
    )
