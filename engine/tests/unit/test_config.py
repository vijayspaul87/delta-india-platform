def test_unsupported_candle_resolutions_are_dropped_not_fatal():
    from engine.common.config import Settings

    s = Settings(md_candle_resolutions="1m,5m,10m,15m,30m,1h,2h,4h,1d", _env_file=None)
    assert s.md_resolution_list == ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "1d"]
    assert s.md_resolution_rejected == ["10m"]


def test_signal_alerts_watch_every_symbol_alike():
    """The signal alerts watch every market data symbol the same way by default (the bot still
    trades only TRADE_SYMBOLS); SIGNAL_SYMBOLS narrows them."""
    from engine.common.config import Settings

    s = Settings(md_symbols="BTCUSD,ETHUSD,XAUTUSD", trade_symbols="BTCUSD", _env_file=None)
    assert s.signal_symbol_list == ["BTCUSD", "ETHUSD", "XAUTUSD"]
    assert s.trade_symbol_list == ["BTCUSD"]
    s = Settings(md_symbols="BTCUSD,ETHUSD", signal_symbols="ETHUSD", _env_file=None)
    assert s.signal_symbol_list == ["ETHUSD"]
