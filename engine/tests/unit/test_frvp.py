"""FRVP on the server (engine/analysis/frvp.py), the POC retest idea and its backtest helpers."""

from types import SimpleNamespace

from engine.analysis.confluence import confluence
from engine.analysis.frvp import (
    COOLDOWN_S,
    MAX_STOP,
    MIN_STOP,
    frvp_series,
    poc_retests,
    profile,
    swing_leg,
)
from engine.common.mmformat import alert_message
from engine.scripts import frvp_backtest
from engine.strategies.registry import IDEA_STRATEGIES, STRATEGY_NAMES
from engine.strategies.ta import Bar


def _bar(t: int, o: float, h: float, lo: float, c: float, v: float = 1.0) -> Bar:
    return Bar(t, o, h, lo, c, v)


def test_swing_leg_up_and_a_deep_pullback_starts_a_new_leg() -> None:
    up = [_bar(i * 1800, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(40)]
    leg = swing_leg(up)
    assert leg == (up[0].time, up[-1].time, "up")
    # then a fall of more than 61.8 % of the rise: the leg is the fall
    t = 40 * 1800
    down = [_bar(t + j * 1800, 139 - j, 140 - j, 138 - j, 138.5 - j) for j in range(35)]
    leg = swing_leg(up + down)
    assert leg is not None and leg[2] == "down" and leg[0] == up[-1].time
    assert swing_leg(up[:5]) is None and swing_leg([]) is None


def test_profile_poc_is_where_volume_traded() -> None:
    bars = [_bar(i * 60, 100, 110, 90, 100, 1) for i in range(10)]
    bars += [_bar(600 + i * 60, 104, 105, 103, 104, 50) for i in range(5)]  # heavy near 104
    p = profile(bars)
    assert p is not None and 103 <= p["poc"] <= 105 and p["val"] < p["poc"] < p["vah"]
    # no volume at all: a time profile, still a POC
    flat = [_bar(b.time, b.open, b.high, b.low, b.close, 0) for b in bars]
    q = profile(flat)
    assert q is not None and 103 <= q["poc"] <= 105
    assert profile(bars[:2]) is None


def _poc_case() -> tuple[list[Bar], list[Bar], list[object]]:
    """7m candles above a POC of 1000; candle 3 dips to it and closes green at its high."""
    z30 = [_bar(i * 1800, 0, 0, 0, 0) for i in range(4)]
    f = {"poc": 1000.0, "vah": 1010.0, "val": 990.0, "from": 0, "dir": "up"}
    frvp_at: list[object] = [f] * len(z30)
    t0 = 1800 * 2
    ltf = [
        _bar(t0, 1006, 1007, 1004, 1005),
        _bar(t0 + 420, 1005, 1006, 1003, 1004),
        _bar(t0 + 840, 1004, 1005, 1001, 1002),
        _bar(t0 + 1260, 1001, 1006, 999.5, 1005.5),  # the rejection
        _bar(t0 + 1680, 1005, 1006, 999.8, 1005.8),  # the same again: cooldown
    ]
    return ltf, z30, frvp_at


def test_poc_retest_long_with_the_trend() -> None:
    ltf, z30, frvp_at = _poc_case()
    [s] = poc_retests(ltf, 7, z30, frvp_at, [1] * len(ltf), since=0)
    assert s["side"] == "buy" and s["status"] == "frvp" and s["level"] == 1000.0
    assert s["time"] == ltf[3].time and s["entry"] == 1005.5
    # the stop below the candle's low (999.5), 0.1 % padded, within 0.3 - 1.5 %
    assert s["stop"] < 999.5 and MIN_STOP <= (s["entry"] - s["stop"]) / s["entry"] <= MAX_STOP
    assert s["target_2r"] > s["entry"] and "FRVP 1 POC" in s["why"]
    # the second rejection 7m later is within the cooldown
    assert ltf[4].time - ltf[3].time < COOLDOWN_S


def test_no_poc_retest_against_the_trend_or_without_a_profile() -> None:
    ltf, z30, frvp_at = _poc_case()
    assert poc_retests(ltf, 7, z30, frvp_at, [-1] * len(ltf), since=0) == []
    assert poc_retests(ltf, 7, z30, frvp_at, [0] * len(ltf), since=0) == []
    assert poc_retests(ltf, 7, z30, [None] * len(z30), [1] * len(ltf), since=0) == []
    # a red candle at the POC is no rejection
    red = [*ltf[:3], _bar(ltf[3].time, 1006, 1006.5, 999.5, 1001)]
    assert poc_retests(red, 7, z30, frvp_at, [1] * len(red), since=0) == []


def test_poc_retest_stop_is_at_least_the_minimum() -> None:
    z30 = [_bar(i * 1800, 0, 0, 0, 0) for i in range(4)]
    f = {"poc": 1000.0, "vah": 1010.0, "val": 990.0, "from": 0, "dir": "down"}
    t0 = 3600
    ltf = [
        _bar(t0, 998, 999, 997, 998),
        _bar(t0 + 420, 999.4, 1000.1, 999.0, 999.1),  # short: tags 1000, closes red low
    ]
    [s] = poc_retests(ltf, 7, z30, [f] * 4, [-1, -1], since=0)
    assert s["side"] == "sell"
    assert abs((s["stop"] - s["entry"]) / s["entry"] - MIN_STOP) < 0.0002


def test_frvp_series_profiles_the_leg() -> None:
    z30 = [_bar(i * 1800, 100 + i, 101 + i, 99 + i, 100.5 + i, 5) for i in range(40)]
    fifteen = [
        _bar(i * 900, 100 + i / 2, 101 + i / 2, 99 + i / 2, 100 + i / 2, 5) for i in range(80)
    ]
    fr = frvp_series(z30, fifteen, from_k=30)
    assert all(x is None for x in fr[:30])
    last = fr[-1]
    assert last is not None and last["dir"] == "up" and last["val"] < last["poc"] < last["vah"]


def test_confluence_counts_the_frvp_poc_as_a_level() -> None:
    from engine.tests.unit.test_confluence import _down_then_retest

    z = _down_then_retest()
    k_last = len(z) - 1
    far = {"val": 10.0, "vah": 20.0, "poc": 15.0}
    poc = z[-1].high - 0.2  # the rejected candle's high is at the FRVP POC
    zone = SimpleNamespace(top=z[-1].high + 0.2, btm=z[-1].high - 0.8)
    res = confluence(
        z,
        lambda k: -1,
        lambda k: (None, zone if k == k_last else None),
        lambda k: far,
        z[k_last].time,
        frvp_poc_at=lambda k: poc,
    )
    assert res and "FRVP POC" in res[0]["why"]
    # a level alone (no supply zone) is not enough any more
    alone = confluence(z, lambda k: -1, lambda k: (None, None), lambda k: far, z[k_last].time,
                       frvp_poc_at=lambda k: poc)  # fmt: skip
    assert alone == []


def test_frvp_idea_is_routed_and_named() -> None:
    assert IDEA_STRATEGIES["frvp"] == "frvp_poc" and "FRVP" in STRATEGY_NAMES["frvp_poc"]
    msg = alert_message(
        "info",
        "signal.frvp",
        "FRVP POC BUY BTCUSD: retest of the POC 100,000 held at 100,400",
        "",
        {
            "symbol": "BTCUSD",
            "side": "buy",
            "entry": 100400.0,
            "stop": 99800.0,
            "target_2r": 101600.0,
            "level": 100000.0,
            "why": "retest of the FRVP 1 POC 100,000.0 (swing up) with the 4h trend up",
        },
    )
    text = str(msg)
    assert "FRVP POC retest" in text and "mm_actions" not in text


def test_backtest_runs_the_ideas_through_the_simulator() -> None:
    ltf, _z30, _f = _poc_case()
    found = poc_retests(ltf, 7, _z30, _f, [1] * len(ltf), since=0)
    # a long run up after the idea: the 2R target is hit
    more = [
        _bar(ltf[-1].time + 420 * (j + 1), 1006 + j, 1008 + j, 1005 + j, 1007 + j)
        for j in range(30)
    ]
    bars = ltf + more
    ev = SimpleNamespace(htf_trend=[1] * len(bars), atr=[2.0] * len(bars))
    a = frvp_backtest.run(bars, ev, found, 2.0, 0.0, 0.001)  # type: ignore[arg-type]
    assert a["trades"] == 1 and a["avg_r"] > 0 and a["n1"] + a["n2"] == 1
    assert "n=  1" in frvp_backtest.line("BTCUSD", "2R", a)
