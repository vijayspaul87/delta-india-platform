"""Market structure, the multi-timeframe strategy (no look-ahead) and the backtester's fills."""

import json
import math
from pathlib import Path

import pytest

from engine.backtest.report import stats
from engine.backtest.sim import Costs, SimConfig, simulate
from engine.strategies.mtf import Evaluation, MtfParams, Signal, evaluate
from engine.strategies.structure import market_structure
from engine.strategies.ta import Bar, resample

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "bayes_parity.json"
T0 = 1_796_947_200


def bars_from(closes, spread=1.0, step=60):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(Bar(T0 + i * step, o, max(o, c) + spread, min(o, c) - spread, c, 1.0))
        prev = c
    return out


def test_structure_swings_are_confirmed_late_and_breaks_are_labelled():
    # up to 110, down to 100, up through 110 (CHoCH up after a down break), then higher
    path = [100, 104, 108, 110, 107, 103, 100, 102, 105, 109, 112, 115, 113, 111, 116, 118]
    st = market_structure(bars_from(path, spread=0.0), k=2)
    # the swing high at bar 3 (110) is only known at bar 5
    assert math.isnan(st[4].swing_high) and st[5].swing_high == 110
    breaks = [(i, s.bos_up, s.choch_up) for i, s in enumerate(st) if s.bos_up or s.choch_up]
    assert breaks[0] == (10, False, True)  # first break of 110: character change (trend unknown)
    assert any(b for _, b, _ in breaks[1:]) or len(breaks) == 1


def test_params_from_params_and_defaults():
    p = MtfParams.from_params({"ltf_minutes": 3.0, "setups": ["pullback", 5], "rr": "x"})
    assert p.ltf_minutes == 3 and p.setups == ["pullback"] and p.rr == 0.0
    d = MtfParams()
    assert (d.htf_minutes, d.ltf_minutes, d.htf_mode, d.entry_mode) == (240, 7, "ema", "limit")


def fixture_bars():
    data = json.loads(FIXTURE.read_text())
    return [
        Bar(b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"])
        for b in data["bars"]
    ]


@pytest.mark.parametrize("variant", ["setups", "bands"])
def test_no_look_ahead_signals_do_not_change_when_newer_bars_arrive(variant):
    ltf = fixture_bars()  # 1501 real 3m bars
    p = MtfParams.from_params(
        {"ltf_minutes": 3, "htf_minutes": 60, "htf_ema_fast": 5, "htf_ema_slow": 10,
         "setups": ["pullback", "reversal", "bos_retest"], "min_stop_pct": 0.05}
        if variant == "setups"
        else {"ltf_minutes": 3, "htf_minutes": 60, "setups": ["ob_retest"],
              "trend_source": "ltf_bayes", "min_stop_pct": 0.05}
    )  # fmt: skip
    one_min = ltf  # resampling 3m bars into 1h is exact (3 divides 60)
    full = evaluate(ltf, resample(one_min, 60), p)
    assert sum(s is not None for s in full.signals) > 0
    for cut in (700, 1000, 1300):
        part_ltf = ltf[:cut]
        part = evaluate(part_ltf, resample(part_ltf, 60), p)
        assert part.htf_trend == full.htf_trend[:cut]
        assert part.signals[: cut - 1] == full.signals[: cut - 1]


def flat_eval(n, signals=None, atr=1.0):
    sig = [None] * n
    for k, v in (signals or {}).items():
        sig[k] = v
    return Evaluation([1] * n, sig, [atr] * n)


ZERO = Costs(taker=0.0, maker=0.0, gst=0.0, slippage=0.0, contract_value=1.0)


def test_market_entry_stop_and_target_with_costs_and_pessimistic_bars():
    bars = bars_from([100, 100, 101, 103, 106, 99], spread=0.0)
    ev = flat_eval(6, {1: Signal(1, 1, "pullback", 98.0, 0.0, 100.0)})
    res = simulate(bars, ev, SimConfig(equity=1000, risk_pct=1, rr=2, breakeven_r=0, costs=ZERO))
    (t,) = res.trades
    assert (t.entry_bar, t.entry, t.contracts) == (2, 100.0, 5)  # next open; 10 USD / 2 USD risk
    assert t.reason == "target" and t.exit == 104.0 and t.r == 2.0
    # both stop and target inside one bar: the stop is assumed first
    wide = [Bar(T0, 100, 100, 100, 100), Bar(T0 + 60, 100, 100, 100, 100),
            Bar(T0 + 120, 100, 105, 97, 101)]  # fmt: skip
    res = simulate(wide, flat_eval(3, {1: Signal(1, 1, "p", 98.0, 0.0, 100.0)}),
                   SimConfig(equity=1000, rr=2, breakeven_r=0, costs=ZERO))  # fmt: skip
    assert res.trades[0].reason == "stop" and res.trades[0].r == -1.0
    # fees and slippage come off the result
    res = simulate(
        bars, ev, SimConfig(equity=1000, rr=2, breakeven_r=0, costs=Costs(contract_value=1.0))
    )
    t = res.trades[0]
    assert t.fees > 0 and t.pnl < t.r_gross * 10


def test_limit_entry_fills_only_on_a_retrace_and_expires():
    sig = Signal(1, 1, "pullback", 95.0, 0.0, 100.0)
    up = [Bar(T0 + i * 60, *v) for i, v in enumerate(
        [(100, 100, 100, 100), (100, 100, 100, 100), (101, 103, 100.5, 103), (103, 106, 102, 106),
         (106, 109, 105, 109), (109, 112, 108, 112)]
    )]  # fmt: skip  # never back to 100
    res = simulate(
        up, flat_eval(6, {1: sig}), SimConfig(entry_mode="limit", limit_bars=3, costs=ZERO)
    )
    assert res.trades == []
    dip = [Bar(T0 + i * 60, *v) for i, v in enumerate(
        [(100, 100, 100, 100), (100, 100, 100, 100), (101, 102, 99.5, 101), (101, 110, 101, 109)]
    )]  # fmt: skip
    res = simulate(dip, flat_eval(4, {1: sig}),
                   SimConfig(entry_mode="limit", rr=0, trail_atr=0, costs=ZERO))  # fmt: skip
    (t,) = res.trades
    assert t.entry_bar == 2 and t.entry == 100.0 and t.reason == "end"


def test_trailing_stop_locks_in_profit():
    closes = [100, 100, 102, 106, 110, 114, 113, 104]
    bars = bars_from(closes, spread=0.0)
    ev = flat_eval(len(bars), {1: Signal(1, 1, "pullback", 98.0, 0.0, 100.0)}, atr=2.0)
    res = simulate(
        bars, ev, SimConfig(rr=0, trail_atr=3, trail_after_r=1, breakeven_r=0, costs=ZERO)
    )
    (t,) = res.trades
    assert t.reason == "trail" and t.exit == 108.0  # best 114 - 3 x ATR 2
    assert stats(res.trades, 10_000)["trades"] == 1


def test_cli_keeps_params_from_json(tmp_path, capsys):
    """--ltf/--htf left out must not blank out the same settings given in --params."""
    from engine.scripts.backtest_mtf import main

    candles = [
        {"time": T0 + 60 * i, "open": 100 + math.sin(i / 50), "high": 101 + math.sin(i / 50),
         "low": 99 + math.sin(i / 50), "close": 100 + math.sin((i + 1) / 50), "volume": 1}
        for i in range(3000)
    ]  # fmt: skip
    f = tmp_path / "c.json"
    f.write_text(json.dumps(candles))
    out = tmp_path / "r.json"
    assert main(["--json", str(f), "--params", '{"ltf_minutes": 15}', "--out", str(out)]) == 0
    assert json.loads(out.read_text())["config"]["params"]["ltf_minutes"] == 15
    assert main(["--json", str(f), "--ltf", "5", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["config"]["params"]["ltf_minutes"] == 5
    capsys.readouterr()


def test_warmup_follows_the_trend_source():
    from engine.backtest.run import warmup_minutes

    assert warmup_minutes(MtfParams()) == 240 * 200  # 4h EMA 200
    bands = MtfParams(ltf_minutes=15, trend_source="ltf_bayes", setups=["ob_retest"])
    assert warmup_minutes(bands) == 15 * 1510


def test_trend_zones_settings_are_accepted_on_30m() -> None:
    """Trend zones (docs/strategies/trend_zones.md): OB bands with 30m zones and the 4h EMA
    trend. The form accepts 20 / 30 / 60 minute entries; other values stay refused."""
    from engine.strategies.registry import InvalidParams, validate

    tz = {"ltf_minutes": 30, "trend_source": "htf", "htf_mode": "ema", "htf_minutes": 240}
    assert validate("ob_bands", tz, ["BTCUSD"]) == tz
    for m in (20, 60):
        assert validate("ob_bands", {"ltf_minutes": m}, ["BTCUSD"])["ltf_minutes"] == m
    with pytest.raises(InvalidParams):
        validate("ob_bands", {"ltf_minutes": 10}, ["BTCUSD"])


def test_trend_zones_evaluates_on_30m_bars() -> None:
    closes = [100 + 10 * math.sin(i / 300) + i * 0.002 for i in range(60 * 24 * 40)]
    one = bars_from(closes)
    p = MtfParams.from_params(
        {
            "ltf_minutes": 30,
            "trend_source": "htf",
            "htf_mode": "ema",
            "htf_minutes": 240,
            "setups": ["ob_retest"],
        }
    )
    ltf, htf = resample(one, 30), resample(one, 240)
    ev = evaluate(ltf, htf, p)
    assert len(ev.signals) == len(ltf) and set(ev.htf_trend) <= {-1, 0, 1}
    assert all(s.setup == "ob_retest" for s in ev.signals if s is not None)


def test_zones_from_a_higher_timeframe_never_peek_ahead() -> None:
    from engine.strategies.mtf import zone_at

    one = bars_from([100 + (i % 50) for i in range(600)])
    ltf, zone = resample(one, 7), resample(one, 30)
    idx = zone_at(ltf, zone, 7, 30)
    for b, k in zip(ltf, idx, strict=True):
        if k >= 0:  # the zone bar used has closed by the entry bar's close...
            assert zone[k].time + 1800 <= b.time + 420
        nxt = k + 1  # ...and the next one has not
        if nxt < len(zone):
            assert zone[nxt].time + 1800 > b.time + 420


def test_ob_zones_7m_defaults_and_filters() -> None:
    from engine.strategies.registry import OB_ZONES_7M_DEFAULTS, SCHEMAS

    p = OB_ZONES_7M_DEFAULTS
    assert (p.ltf_minutes, p.zone_minutes, p.htf_minutes, p.trend_source) == (3, 30, 240, "htf")
    assert p.zone_atr and p.strong_close and p.trail_atr == 10 and p.setups == ["ob_retest"]
    assert "ob_zones_7m" in SCHEMAS
    # a trending series with pullbacks: zone ATR feeds the stops (ev.atr is the 30m ATR)
    closes = [100 + i * 0.01 + 3 * math.sin(i / 90) for i in range(60 * 24 * 40)]
    one = bars_from(closes)
    ltf, htf, zone = resample(one, 7), resample(one, 240), resample(one, 30)
    ev = evaluate(ltf, htf, p, zone)
    ev7 = evaluate(ltf, htf, MtfParams.from_params({**p.__dict__, "zone_atr": False}), zone)
    tail = [x for x in ev.atr[-50:] if not math.isnan(x)]
    tail7 = [x for x in ev7.atr[-50:] if not math.isnan(x)]
    assert tail and tail7 and sum(tail) / len(tail) > sum(tail7) / len(tail7)  # 30m ATR > 7m
    # strong close only removes entries, never adds
    loose = evaluate(ltf, htf, MtfParams.from_params({**p.__dict__, "strong_close": False}), zone)
    n = lambda e: sum(1 for s in e.signals if s is not None)  # noqa: E731
    assert n(ev) <= n(loose)
    for s in ev.signals:
        if s is not None:
            b = ltf[s.bar]
            pos = (b.close - b.low) if s.side == 1 else (b.high - b.close)
            assert pos >= 0.6 * (b.high - b.low) - 1e-9


def test_value_area_and_filter() -> None:
    from engine.strategies.mtf import MtfParams, Signal, value_area, value_area_filter
    from engine.strategies.ta import Bar

    # 3 days of 30m bars: mostly 100-102, one spike to 110
    bars = [Bar(i * 1800, 101, 102, 100, 101, 0) for i in range(144)]
    bars[70] = Bar(70 * 1800, 101, 110, 100, 109, 0)
    lo, hi = value_area(bars, 3, 30)
    assert 99.5 < lo <= 100.1 and 101 < hi < 103  # 70 % of the time; the spike is outside
    assert value_area(bars[:50], 3, 30) is None  # not enough history
    p = MtfParams(ltf_minutes=30, value_area_days=3)
    sigs = [None] * 144 + [Signal(144, 1, "pullback", 99.0, 0.0, 101.0)]
    sigs += [Signal(145, -1, "pullback", 111.0, 0.0, 109.0)]
    ltf = [*bars, Bar(144 * 1800, 101, 102, 100, 101, 0), Bar(145 * 1800, 101, 102, 100, 101, 0)]
    out = value_area_filter(ltf, None, p, sigs)
    assert out[144] is not None and out[145] is None  # inside value kept, outside dropped
