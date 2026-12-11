-- The owner's indicator as a strategy: trade the order-block bands in the trend.
INSERT INTO strategies (name, state, paused, description) VALUES
  ('ob_bands', 'backtested', TRUE,
   'Order-block bands: trend from the Bayesian indicator on 15m candles; when price comes back '
   'into the newest unbroken band and is rejected (bullish close above a demand band in an '
   'uptrend, bearish close below a supply band in a downtrend), enter with a limit order, stop '
   'beyond the band (min 0.6%), ATR trailing stop after 1R. Backtest on 180 days of testnet mark '
   'prices, after costs: BTC +0.41R/trade over 86 trades (PF 1.69, max DD 12%), ETH +0.14R over '
   '95 (PF 1.20, max DD 15%); positive in both halves on both coins. The 7m version lost money. '
   'Details: docs/strategies/mtf_trend.md. Live runner not built yet.')
ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description;
