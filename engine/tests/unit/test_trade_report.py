"""Report card for your own trades: buckets, bad hours, insights, slippage."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.report import (
    entry_slip_bps,
    exit_slip_bps,
    hold_bucket,
    is_own,
    report_card,
)


def trade(hour_utc: int, pnl: str, side="long", trend="with", fees="1", r=None, minutes=30):
    opened = datetime(2026, 12, 14, hour_utc, 0, tzinfo=UTC)  # a Monday
    return {
        "symbol": "BTCUSD", "side": side, "opened_at": opened,
        "closed_at": opened + timedelta(minutes=minutes), "pnl": D(pnl), "fees": D(fees),
        "trend": trend, "r": r,
    }  # fmt: skip


def test_whose_trade() -> None:
    assert is_own("manual") and is_own("mattermost") and is_own("external") and is_own(None)
    assert not is_own("bot") and not is_own("strategy:ob_bands") and not is_own("autopilot")


def test_buckets_bad_hours_and_insights() -> None:
    # 16:30 UTC = 22:00 IST: three losers against the trend; 04:30 UTC = 10:00 IST: winners
    trades = [trade(16, "-20", trend="against") for _ in range(3)]
    trades += [trade(4, "30", r=D("1.5")) for _ in range(3)]
    for t in trades:
        t["opened_at"] += timedelta(minutes=30)
        t["closed_at"] += timedelta(minutes=30)
    card = report_card(trades)
    s = card["summary"]
    assert s["trades"] == 6 and s["wins"] == 3 and s["net"] == D(24)  # 90 - 60 - 6 fees
    assert s["fees"] == D(6) and s["avg_r"] == D("1.5")
    hours = {b["key"]: b for b in card["by_hour"]}
    assert hours[22]["net"] == D(-63) and hours[10]["win_rate"] == 100.0
    assert card["bad_hours"] == [22]
    assert card["by_weekday"][0]["key"] == "Mon"
    trend = {b["key"]: b["net"] for b in card["by_trend"]}
    assert trend == {"with": D(87), "against": D(-63)}
    text = " ".join(card["insights"])
    assert "22:00-23:00 IST" in text and "against it: 3 trades, -$63.00" in text


def test_empty_and_holds() -> None:
    assert report_card([])["insights"] == ["No closed trades of yours in this period yet."]
    assert hold_bucket(60) == "under 15m" and hold_bucket(7200) == "1-4h"
    assert hold_bucket(3 * 86400) == "over 1d"


def test_slippage() -> None:
    assert entry_slip_bps(1, D(50000), D(50010)) == D(2)  # a long paid 10 more: 2 bps worse
    assert entry_slip_bps(-1, D(50000), D(50010)) == D(-2)  # a short sold higher: better
    assert exit_slip_bps(1, D(49700), D(49650)) == D("10.1")  # long stopped 50 below the stop
