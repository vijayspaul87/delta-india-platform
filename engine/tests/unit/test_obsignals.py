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
