"""Order-flow research helpers: volume value area, series lookups."""

from engine.scripts.flow_research import at, percentile, volume_value_area
from engine.strategies.ta import Bar


def test_volume_value_area_follows_the_volume() -> None:
    # equal time at 100-101 and 104-105, but the volume traded at 104-105
    bars = [Bar(i * 60, 100.5, 101, 100, 100.5, 1) for i in range(50)]
    bars += [Bar((50 + i) * 60, 104.5, 105, 104, 104.5, 100) for i in range(50)]
    lo, hi = volume_value_area(bars)
    assert 103.5 < lo and hi < 105.5
    assert volume_value_area([Bar(0, 1, 1, 1, 1, 0)]) is None  # no volume recorded


def test_series_lookups_use_closed_candles_only() -> None:
    times = [0, 300, 600, 900]
    vals = [1.0, 2.0, 3.0, 4.0]
    assert at(times, vals, 900) == 3.0  # the 900 candle closes at 1200
    assert at(times, vals, 100) is None
    many = list(range(0, 300 * 600, 300))
    assert percentile(many, [float(i) for i in range(600)], 300 * 600) == 1.0
    assert percentile(times, vals, 1200) is None  # too little history
