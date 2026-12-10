from datetime import UTC, datetime

from engine.common.trading.state import ts_us


def test_ts_us_accepts_documented_and_live_formats():
    assert ts_us("1725865012000000") == 1725865012000000  # docs: µs string
    assert ts_us(1725865012000000) == 1725865012000000
    assert ts_us("2024-09-09T06:56:52Z") == 1725865012000000  # live demo: ISO 8601
    assert ts_us("2024-09-09T06:56:52.123456Z") == 1725865012123456
    assert ts_us("2024-09-09T06:56:52+00:00") == 1725865012000000


def test_ts_us_unparseable_is_now():
    now = int(datetime.now(UTC).timestamp() * 1e6)
    for v in (None, "", "garbage"):
        assert abs(ts_us(v) - now) < 5_000_000
