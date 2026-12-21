"""The chart's "What's happening" summary: rules only, from trend, structure and big orders."""

from engine.analysis.story import compose, story_text
from engine.analysis.trend import Frame, Report

NOW = 1_800_000_000.0


def report(bias: str, trend: int, rsi: float) -> Report:
    frames = [Frame(tf, 45000.0, 45100.0, 45300.0, rsi, 0.5, -2.0, trend)
              for tf in ("15m", "1h", "4h", "1d")]  # fmt: skip
    return Report("BTCUSD", 45000.0, frames, 9 * trend, 9, bias, 44800.0, 47300.0, 300.0,
                  "", [])  # fmt: skip


def smc(trend: str) -> dict:
    return {
        "minutes": 15, "trend": trend, "last_bar": NOW - 60, "price": 45000.0,
        "events": [{"time": NOW - 900, "kind": "BOS", "side": "down", "level": 45200.0}],
        "range": {"high": 46100.0, "low": 44900.0, "eq": 45500.0, "zone": "discount"},
        "signals": [{"time": NOW - 1200, "side": "sell", "entry": 45150.0, "stop": 45400.0,
                     "target_2r": 44650.0}],
    }  # fmt: skip


def flow(buys: float, sells: float, walls: bool = True) -> dict:
    trades = []
    if buys:
        trades.append({"time": NOW - 600, "side": "buy", "size": 10, "price": 45000, "usd": buys})
    if sells:
        trades.append({"time": NOW - 300, "side": "sell", "size": 10, "price": 45000,
                       "usd": sells})  # fmt: skip
    # an old trade outside the hour does not count
    trades.append({"time": NOW - 7200, "side": "buy", "size": 99, "price": 45000, "usd": 9e9})
    w = (
        [
            {"side": "buy", "price": 44800.0, "size": 5, "usd": 1.2e6, "live": True},
            {"side": "buy", "price": 44600.0, "size": 5, "usd": 2e6, "live": True},
            {"side": "sell", "price": 45600.0, "size": 5, "usd": 8e5, "live": True},
            {"side": "sell", "price": 45100.0, "size": 5, "usd": 8e5, "live": False},
        ]
        if walls
        else []
    )
    return {"symbol": "BTCUSD", "trades": trades, "walls": w}


def test_sellers_in_control_and_stretched():
    d = compose("BTCUSD", report("strong down", -1, 28.0), smc("down"), flow(4e5, 2.1e6), now=NOW)
    assert d["tone"] == -1 and d["headline"] == "Sellers in control"
    topics = [p["topic"] for p in d["points"]]
    assert topics == ["Trend", "Momentum", "Structure", "Signal", "Big trades", "Walls", "Range"]
    text = {p["topic"]: p["text"] for p in d["points"]}
    assert "oversold" in text["Momentum"]
    assert "$400k" in text["Big trades"] and "$2.10M" in text["Big trades"]
    assert "big sellers lead" in text["Big trades"]
    assert "1 big buy (" in text["Big trades"] and "1 big sell (" in text["Big trades"]
    # the nearest live walls on each side; a pulled wall is left out
    assert "44,800.0 ($1.20M)" in text["Walls"] and "45,600.0 ($800k)" in text["Walls"]
    assert "45,100" not in text["Walls"]
    assert "don't chase a sell" in d["bottom_line"] and "wrong above 47,300.0" in d["bottom_line"]


def test_buyers_in_control_not_stretched():
    d = compose("BTCUSD", report("up", 1, 55.0), smc("up"), flow(3e6, 1e5), now=NOW)
    assert d["tone"] == 1 and d["headline"] == "Buyers in control"
    assert d["bottom_line"].startswith("Buyers in control: buys on pullbacks")
    assert "wrong below 44,800.0" in d["bottom_line"]


def test_big_players_against_the_trend_are_flagged():
    d = compose("BTCUSD", report("down", -1, 45.0), smc("down"), flow(3e6, 0), now=NOW)
    assert d["tone"] == -1
    assert "big buyers are pushing against the trend" in d["bottom_line"]


def test_mixed_reads_are_no_clear_direction():
    d = compose("BTCUSD", report("neutral", 0, 50.0), smc("up"), flow(0, 0, walls=False), now=NOW)
    assert d["tone"] == 0 and d["headline"] == "No clear direction"
    assert "range 44,800.0 - 47,300.0" in d["bottom_line"]
    assert any("quiet" in p["text"] for p in d["points"])


def test_nothing_to_read():
    d = compose("BTCUSD", None, None, None, now=NOW)
    assert d["points"] == [] and d["headline"] == "Not enough data yet"


def test_text_for_jarvis():
    d = compose("BTCUSD", report("down", -1, 45.0), smc("down"), flow(1e5, 9e5), now=NOW)
    t = story_text(d)
    assert t.startswith("What's happening on BTCUSD: Sellers in control.")
    assert "- Structure:" in t and "Bottom line:" in t and "not advice" in t


def test_the_call_buy_sell_or_wait_with_prices_from_the_walls():
    # sellers lead, oversold: wait; sell a bounce to the sell wall or a break of the buy wall
    d = compose("BTCUSD", report("strong down", -1, 28.0), smc("down"), flow(4e5, 2.1e6), now=NOW)
    assert d["call"] == {
        "side": "WAIT",
        "text": (
            "Sellers lead, but price is oversold: don't sell here. Sell a bounce to 45,600.0"
            " (sell wall), stop 45,645.0. Or sell if a candle closes below 44,800.0."
        ),
    }
    # sellers lead, room to the floor: sell, stop above the sell wall, target the buy wall
    d = compose("BTCUSD", report("down", -1, 45.0), smc("down"), flow(1e5, 9e5), now=NOW)
    assert d["call"]["side"] == "SELL"
    assert d["call"]["text"] == (
        "SELL near 45,000.0 or on a bounce to 45,600.0 (sell wall); stop 45,645.0;"
        " target 44,800.0 (buy wall)."
    )
    # sellers lead but price sits on a buy wall: wait
    f = flow(1e5, 9e5)
    f["walls"][0]["price"] = 44_980.0
    d = compose("BTCUSD", report("down", -1, 45.0), smc("down"), f, now=NOW)
    assert d["call"]["side"] == "WAIT" and "sitting on support at 44,980.0" in d["call"]["text"]
    # buyers lead: buy, stop under the buy wall, target the sell wall
    d = compose("BTCUSD", report("up", 1, 55.0), smc("up"), flow(3e6, 1e5), now=NOW)
    assert d["call"] == {
        "side": "BUY",
        "text": (
            "BUY near 45,000.0 or on a pullback to 44,800.0 (buy wall); stop 44,755.0;"
            " target 45,600.0 (sell wall)."
        ),
    }
    # nobody leads: wait, buy at the floor / sell at the ceiling if they hold
    d = compose("BTCUSD", report("neutral", 0, 50.0), smc("up"), flow(0, 0), now=NOW)
    assert d["call"]["side"] == "WAIT" and "Buy near 44,800.0" in d["call"]["text"]
    assert "Sell near 45,600.0" in d["call"]["text"]
    # no walls: the day's range stands in
    d = compose("BTCUSD", report("down", -1, 45.0), smc("down"), flow(0, 0, walls=False), now=NOW)
    assert d["call"]["text"].endswith("stop 47,345.0; target 44,800.0.")
    assert "Call: SELL." in story_text(d)
