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


def test_news_card_explains_in_plain_words_for_btc_and_gold() -> None:
    from engine.agents.news import explain, score

    _, _, terms = score("BoJ raises rate; ECB rate cut, interest rates, dollar, euro", "forex")
    why = explain(terms)
    assert "central bank" in why and "stronger dollar" in why and "gold" in why
    assert explain([]).startswith("It matched")
    p = {"topic": "forex", "source": "FXStreet", "why": why, "terms": ", ".join(terms)}
    a = att("important", "news.major", "Forex: AUD weakens", "", p)
    assert "Why it matters for BTC and gold:" in a["text"] and "_Matched: ecb" in a["text"]
    assert "BTC / ETH" not in a["text"]


def test_watch_status_says_which_account_and_shows_pnl_once() -> None:
    body = (
        "symbol: BTCUSD\naccount: LIVE · Delta testnet (test money)\nopened_by: Autopilot"
        "\npnl: 3427.64"
    )
    a = att("info", "watch.status", "LIVE TESTNET BTCUSD SHORT 2000: +$3427.64", body,
            {"pnl": "3427.64", "account": "x"})  # fmt: skip
    titles = [f["title"] for f in a["fields"]]
    assert titles.count("PnL") == 1 and "Pnl" not in titles
    assert "Account" in titles and "Opened by" in titles and a["title"].startswith(":eyes: LIVE")


def test_monitor_names_the_account_and_who_opened_the_position() -> None:
    import asyncio

    from engine.agents.setups.monitor import TradeMonitor

    class Pool:
        def __init__(self, row):
            self.row = row

        async def fetchrow(self, *_a):
            return self.row

    m = TradeMonitor(Pool({"strategy": "autopilot"}), None, "", env="testnet")  # type: ignore[arg-type]
    assert m.tag() == "LIVE TESTNET" and "test money" in m.account()
    assert asyncio.run(m.opened_by("BTCUSD")) == "Autopilot"
    prod = TradeMonitor(Pool(None), None, "", env="production")  # type: ignore[arg-type]
    assert prod.tag() == "LIVE REAL" and "real money" in prod.account()
    assert asyncio.run(prod.opened_by("BTCUSD")) == "you (manual order)"


def test_jarvis_answer_card_says_it_never_trades() -> None:
    p = {"severity": "important", "agent": "jarvis:answer:4", "note": "**What happened:** x",
         "task": 4}  # fmt: skip
    a = att("important", "jarvis.answer", "JARVIS · Morning plan 18 Dec", "", p)
    assert a["title"].startswith(":robot_face: JARVIS") and "**What happened:** x" in a["text"]
    assert "never places orders" in a["text"]


def test_jarvis_backtest_card() -> None:
    p = {"severity": "important", "agent": "jarvis:backtest:2", "note": "Backtest #2: ...",
         "backtest": 2}  # fmt: skip
    a = att("important", "jarvis.backtest", "JARVIS · backtest #2 done", "", p)
    assert a["title"].startswith(":test_tube: JARVIS") and "Backtest #2" in a["text"]
    assert "no orders" in a["text"] and "Backtest lab" in a["text"]


def test_jarvis_code_card() -> None:
    p = {"severity": "important", "agent": "jarvis:code:4", "note": "PR #9: Tests passed.",
         "change": 4, "pr": 9}  # fmt: skip
    a = att("important", "jarvis.code", "Change ready: Gold shading", "", p)
    assert a["title"] == ":hammer_and_wrench: Change ready: Gold shading"
    assert "Tests passed" in a["text"] and "only you send, merge and deploy" in a["text"]
    assert not a.get("fields")


def test_jarvis_proposal_card_says_how_to_approve() -> None:
    p = {"severity": "important", "agent": "jarvis:proposal:3", "note": "60 trades, +0.5R",
         "proposal": 3}  # fmt: skip
    title = "JARVIS proposes: Turn the BTCUSD autopilot LIVE"
    a = att("important", "jarvis.proposal", title, "", p)
    assert a["title"].startswith(":raised_hand: JARVIS proposes") and "60 trades" in a["text"]
    assert "Approve or reject on the Jarvis screen" in a["text"] and "expires in 24 h" in a["text"]


def test_jarvis_view_rides_in_the_same_card() -> None:
    from engine.common.mmformat import alert_message

    msg = alert_message(
        "info", "chart.level", "Gold at 3,656", "price: 3656", {"jarvis": "a bounce"}
    )
    att = msg["attachments"][0]
    assert att["text"].endswith("**Jarvis:** a bounce") and att["title"].endswith("Gold at 3,656")
    plain = alert_message("info", "chart.level", "Gold at 3,656", "price: 3656", {})
    assert "Jarvis" not in str(plain)


def test_claude_signal_card():
    v = {"call": "BUY", "idea_side": "buy", "agree": 3, "against": 1, "frames_n": 4,
         "confidence": "medium", "why": "", "frames": []}  # fmt: skip
    p = {"severity": "important", "title": "🟢 BUY 3/4 · Claude BUY BTCUSD at 50,000.0",
         "verdict": v, "verdict_card": "### 🟢 **BUY** 🟢", "side": "buy", "entry": 50_000,
         "stop": 49_800, "target_2r": 50_400, "target_4r": 50_800, "trend": "up",
         "why": "back into a fresh demand zone", "strategy": "ob_zones_7m",
         "rules_say": "1h RSI 72: overbought"}  # fmt: skip
    m = alert_message("important", "signal.claude", p["title"], "", p)
    att = m["attachments"][0]
    assert att["color"] == GREEN and att["title"].startswith(":brain:")
    assert "**Claude's BUY** by ob_zones_7m: back into a fresh demand zone." in att["text"]
    assert "timeframe rules would wait: 1h RSI 72" in att["text"]
    assert "50,400.0" in att["text"] and "strategy of the week" in att["text"]
