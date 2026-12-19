"""Confluence ideas: the indicators' checklist on 30m candles, a probable BUY / SELL."""

from types import SimpleNamespace

from engine.analysis.confluence import ATR_N, MAX_SCORE, STOP_ATR, confluence, rsi, trend_line_at
from engine.common.mmformat import alert_message
from engine.strategies.ta import Bar, atr


def _down_then_retest() -> list[Bar]:
    """30m candles: a steady fall in waves (lower highs), then a rally back into a supply
    zone and a red candle closing at its low: a sell location with a rejection."""
    bars, p = [], 1000.0
    for i in range(140):
        p += -0.25 + (0.6 if i % 10 >= 7 else 0)  # down, with small bounces
        bars.append(Bar(i * 1800, p + 0.1, p + 0.4, p - 0.4, p, 1))
    t = 140 * 1800
    last = bars[-1].close
    for j in range(6):  # the rally up to the zone
        q = last + j * 0.9
        bars.append(Bar(t + j * 1800, q - 0.3, q + 0.3, q - 0.5, q, 1))
    top = bars[-1].close
    bars.append(Bar(t + 6 * 1800, top + 0.2, top + 0.6, top - 2.0, top - 1.9, 1))  # rejected
    return bars


def test_a_probable_sell_when_the_indicators_agree() -> None:
    z = _down_then_retest()
    k_last = len(z) - 1
    zone = SimpleNamespace(top=z[-1].high + 0.2, btm=z[-1].high - 0.8)
    res = confluence(
        z,
        lambda k: -1,  # 4h down trend
        lambda k: (None, zone if k == k_last else None),
        lambda k: {"val": 900.0, "vah": 1100.0, "poc": 1000.0},
        z[k_last].time,
    )
    [s] = res
    assert s["side"] == "sell" and s["status"] == "confluence" and s["max"] == MAX_SCORE
    assert s["score"] >= 6 and "supply zone" in s["why"]
    checks = {c["name"]: c["ok"] for c in s["checklist"]}
    assert checks["4h trend"] and checks["location"] and checks["rejection candle"]
    assert s["stop"] > z[-1].high and s["target_2r"] < s["entry"]  # stop beyond the candle
    # and beyond the whole zone (its far side, not its near edge) plus 0.2 x the 30m ATR
    a = atr(z, ATR_N)[k_last]
    assert s["stop"] >= round(zone.top * 1.001 + STOP_ATR * a, 1) - 0.1
    # at a level (value area high) but not inside a supply zone: no idea (Jarvis idea #2)
    at_vah = {"val": 900.0, "vah": z[-1].high, "poc": 950.0}
    assert confluence(z, lambda k: -1, lambda k: (None, None), lambda k: at_vah,
                      z[k_last].time) == []  # fmt: skip
    # the same candle without the location: nothing
    far = {"val": 10.0, "vah": 20.0, "poc": 15.0}
    none = confluence(z, lambda k: -1, lambda k: (None, None), lambda k: far, z[k_last].time)
    assert none == []


def test_rsi_and_trend_line_helpers() -> None:
    up = [float(i) for i in range(40)]
    assert rsi(up)[-1] == 100.0
    z = _down_then_retest()
    # a falling LH line exists over the fall, above the closes there
    line = trend_line_at(z, 130, True)
    assert line is not None and line > z[130].close


def test_confluence_card_has_the_checklist() -> None:
    p = {"side": "sell", "entry": 45400.0, "stop": 45800.0, "target_2r": 44600.0,
         "target_4r": 43800.0, "trend": "down", "score": 7, "max": 8,
         "why": "7/8 agree at the LH trend line 45,778",
         "checklist": [{"name": "4h trend", "ok": True, "detail": "down", "weight": 2},
                       {"name": "RSI room", "ok": False, "detail": "RSI 30", "weight": 1}],
         "note": "Confluence"}  # fmt: skip
    att = alert_message("important", "signal.confluence", "PROBABLE SELL", "", p)["attachments"][0]
    t = att["text"]
    assert ":dart: **Probable SELL**: 7/8 agree at the LH trend line 45,778." in t
    assert "| 4h trend (x2) | :white_check_mark: | down |" in t
    assert "| RSI room | :x: | RSI 30 |" in t and "| :dart: **Entry** (limit)" in t
    assert ":mag: **Source:** the chart's indicators on 30m" in t


def test_strong_tier() -> None:
    from engine.agents.setups import is_strong

    s = {"side": "sell", "score": 7, "close_time": 10_000}
    idea = {"status": "idea", "side": "sell", "close_time": 10_000 - 3600}
    assert is_strong(s, [s, idea])  # 7/8 + an OB idea on the same side within 2 h
    assert not is_strong(s, [s, {**idea, "side": "buy"}])
    assert not is_strong(s, [s, {**idea, "close_time": 10_000 - 3 * 3600}])
    assert is_strong({**s, "score": 8}, [])  # 8/8 on its own
    assert not is_strong({**s, "score": 6}, [s, idea])
