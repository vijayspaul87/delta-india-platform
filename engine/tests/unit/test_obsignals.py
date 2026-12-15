"""OB ideas: value-area levels, the Mattermost card."""

from engine.analysis.obsignals import value_area_levels
from engine.common.mmformat import alert_message
from engine.strategies.ta import Bar


def test_value_area_levels() -> None:
    bars = [Bar(i * 1800, 101, 102, 100, 101, 0) for i in range(144)]
    bars[5] = Bar(5 * 1800, 101, 110, 100, 109, 0)
    va = value_area_levels(bars)
    assert va is not None and va["val"] <= va["poc"] <= va["vah"] < 105
    assert value_area_levels(bars[:10]) is None


def test_signal_card() -> None:
    p = {"side": "sell", "entry": 45100, "stop": 45500, "target_2r": 44300, "target_4r": 43500,
         "trend": "down", "value_area": {"val": 44000, "vah": 46000, "poc": 45000},
         "note": "Manual idea"}  # fmt: skip
    att = alert_message("important", "signal.ob", "SELL idea BTCUSD", "", p)["attachments"][0]
    t = att["text"]
    assert "| :octagonal_sign: **Stop-loss** | 45,500.0 | +400 (1R) |" in t
    assert "| :moneybag: Target 2 | 43,500.0 | \u22121,600 (4R) |" in t
    assert "value area 44,000 to 46,000 (POC 45,000)" in t and att["color"] != ""


def test_near_misses_are_flagged_not_alerted(monkeypatch) -> None:
    """A setup removed only by the value-area filter comes back as status "filtered"."""
    import engine.analysis.obsignals as mod
    from engine.strategies.mtf import Evaluation, Signal

    bars = [Bar(i * 60, 100, 101, 99, 100, 1) for i in range(60 * 24 * 2)]
    calls = []

    def fake_eval(ltf, htf, p, zone):
        calls.append(p.value_area_days)
        n = len(ltf)
        sig = [None] * n
        if p.value_area_days == 0:  # without the filter: a signal on the last two bars
            sig[-1] = Signal(n - 1, -1, "ob_retest", 102.0, 0.0, 100.0)
        return Evaluation([-1] * n, sig, [1.0] * n)

    monkeypatch.setattr(mod, "evaluate", fake_eval)
    res = mod.signals_from(bars, 7, 1)
    assert calls == [3, 0]
    [s] = res["signals"]
    assert s["status"] == "filtered" and "value area" in s["why"] and s["side"] == "sell"


def test_near_miss_card_tells_the_story() -> None:
    p = {"side": "sell", "entry": 45920.0, "stop": 46100.0, "target_2r": 45560.0,
         "target_4r": 45200.0, "trend": "down",
         "zone": {"top": 45950.0, "btm": 45800.0, "since": 1797240600},
         "why": "entry outside the 3-day value area",
         "value_area_then": {"val": 46246.0, "vah": 47900.0, "poc": 47780.0},
         "note": "Enter at your own risk: not a strategy signal"}  # fmt: skip
    att = alert_message("info", "signal.near", "SELL? near miss", "", p)["attachments"][0]
    t = att["text"]
    assert "30m **supply order block at 45,800.0 to 45,950.0** (formed 14 Dec" in t
    assert "**rejected at 45,920.0**" in t
    assert "Skipped by the strategy:** entry outside the 3-day value area" in t
    assert "(value area then 46,246.0 to 47,900.0)" in t and "**Enter at your own risk.**" in t
    assert att["color"] == "#f59e0b"
