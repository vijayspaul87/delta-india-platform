-- OB zones, 7m entries: 30m order-block zones, 7m entries in the 4h trend (docs/strategies/ob_zones_7m.md).
INSERT INTO strategies (name, state, paused, description) VALUES
  ('ob_zones_7m', 'backtested', TRUE,
   'Order-block zones from the 30m chart, entries on 7m candles: in the 4h EMA 50/200 trend, a '
   '7m candle dips into the newest unbroken 30m zone and closes back out in the top (long) / '
   'bottom (short) 40 % of its range; stop beyond the zone and a trailing stop 8 x the 30m ATR '
   'after +1R; out when the 4h trend turns. Backtest, 180 days of testnet mark prices, fees in: '
   'BTC +0.82R/trade over 45 trades (PF 2.14), ETH +0.35R over 42 (PF 1.53); most of the profit '
   'came in one trending month (Aug) and the last 60 days were about flat. Paper first. '
   'Details: docs/strategies/ob_zones_7m.md.')
ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description;
