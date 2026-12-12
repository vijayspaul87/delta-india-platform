def test_unsupported_candle_resolutions_are_dropped_not_fatal():
    from engine.common.config import Settings

    s = Settings(md_candle_resolutions="1m,5m,10m,15m,30m,1h,2h,4h,1d", _env_file=None)
    assert s.md_resolution_list == ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "1d"]
    assert s.md_resolution_rejected == ["10m"]
