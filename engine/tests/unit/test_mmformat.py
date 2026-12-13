"""Mattermost layout: colours by type, tidy fields, summary and news cards, /trend reply."""

from engine.analysis.trend import analyze
from engine.common.mmformat import (
    GREEN,
    RED,
    SEVERITY_COLOR,
    TOPIC_COLOR,
    alert_message,
    color_for,
    trend_message,
)
from engine.strategies.ta import Bar


def att(*a):
    return alert_message(*a)["attachments"][0]


def test_summary_card_profit_and_loss() -> None:
    body = "Equity 3,529.41 USD, +12.00 (+0.34%) in 24h\nFills: 2\nOpen positions: BTCUSD +5"
    p = {"equity": "3529.41", "change_24h": "12", "fills": {"manual": 2},
         "positions": {"BTCUSD": 5}, "kill": False}  # fmt: skip
    a = att("important", "summary.daily", "Daily summary: +12.00 USD", body, p)
    assert a["color"] == GREEN and "+12.00 USD" in a["title"]
    vals = {f["title"]: f["value"] for f in a["fields"]}
    assert vals["Equity"] == "3,529.41 USD" and "BTCUSD +5" in vals["Open positions"]
    assert vals["Fills"] == "manual 2" and "Equity" not in a["text"]
    loss = att("important", "summary.daily", "x", "", {**p, "change_24h": "-3", "kill": True})
    assert loss["color"] == RED and "KILL SWITCH" in loss["text"]


def test_generic_fields_and_colours() -> None:
    a = att("info", "fill", "Fill: buy 2 BTCUSD @ 50000", "role: taker\nposition after: 2",
            {"side": "buy"})  # fmt: skip
    assert a["color"] == GREEN and a["title"].startswith(":white_check_mark: Fill")
    assert [f["title"] for f in a["fields"]] == ["Role", "Position after"]
    assert att("info", "fill", "t", "", {"side": "sell"})["color"] == RED
    closed = att("important", "position.closed", "Closed", "", {"realized_pnl": "-4.5"})
    assert closed["color"] == RED and closed["fields"][-1]["value"].endswith("-4.50 USD")


def test_news_card() -> None:
    p = {
        "topic": "crypto",
        "source": "CoinDesk",
        "link": "https://c.test/1",
        "why": "bitcoin, etfs",
    }
    a = att("important", "news.major", "Crypto: Bitcoin ETF outflows", "", p)
    assert a["color"] == TOPIC_COLOR["crypto"] and a["title_link"] == "https://c.test/1"
    assert a["title"].endswith("Bitcoin ETF outflows") and "bitcoin, etfs" in a["text"]
    bad = att("important", "news.major", "x", "", {**p, "link": "javascript:alert(1)"})
    assert "title_link" not in bad


def test_trend_message_renders() -> None:
    bars = [Bar(i * 3600, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(120)]
    r = analyze("BTCUSD", {"1h": bars, "4h": bars}, 0.05)
    assert r is not None
    m = trend_message(r)
    a = m["attachments"][0]
    assert m["response_type"] == "in_channel" and a["color"] == GREEN
    assert "BTCUSD trend" in a["title"] and "What to do" in a["text"] and "| 1h |" in a["text"]


def test_backup_check_colours() -> None:
    assert color_for("backup.ok", "info", {}) == GREEN
    assert color_for("backup.ok", "important", {}) == SEVERITY_COLOR["important"]
    assert color_for("backup.failed", "critical", {}) == SEVERITY_COLOR["critical"]


def test_weekly_report_card() -> None:
    body = (
        "Equity 10,070.00 USD, +$70.00 (+0.70%) this week\n"
        "Your trades: 3 closed, 2 won (67%), net +$70.00 (last week -$50.00)\n"
        "Per symbol: BTCUSD +$50.00\n"
        "Bot PAPER: 3 trades, 2 won (67%), net +$14.60, average +0.97R"
    )
    payload = {"equity": "10070", "change_7d": "70", "net": "70", "trades": 3,
               "win_rate": 67, "prev_net": "-50"}  # fmt: skip
    (att,) = alert_message("important", "summary.weekly", "Weekly report", body, payload)[
        "attachments"
    ]
    assert att["color"] == GREEN and "Weekly report" in att["title"] and "+70.00" in att["title"]
    fields = {f["title"]: f["value"] for f in att["fields"]}
    assert fields["Your trades"] == "3 closed · win 67%"
    assert "-50.00" in fields["Net (last week)"]
    assert "Per symbol" in att["text"] and "Bot PAPER" in att["text"]
    assert "Equity" not in att["text"]
    quiet = alert_message("important", "summary.weekly", "Weekly report", "", {"trades": 0})
    assert quiet["attachments"][0]["fields"][2]["value"] == "none closed"


def test_rupees_on_the_summary_cards() -> None:
    payload = {"equity": "10070", "change_24h": "70", "usd_inr": "85"}
    (att,) = alert_message("important", "summary.daily", "Daily summary", "", payload)[
        "attachments"
    ]
    fields = {f["title"]: f["value"] for f in att["fields"]}
    assert fields["Equity"] == "10,070.00 USD\n≈ ₹8,55,950"
    assert fields["24h change"].endswith("+70.00 USD\n≈ +₹5,950")
    (att,) = alert_message("important", "summary.daily", "Daily summary", "", {"equity": "1"})[
        "attachments"
    ]
    assert "₹" not in str(att["fields"])  # no rate: no rupees
