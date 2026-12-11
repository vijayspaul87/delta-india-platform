-- Register the platform's known strategies so the Strategies board shows them.
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS description TEXT;

INSERT INTO strategies (name, state, paused, description) VALUES
  ('vj_bayes_ob', 'research', TRUE,
   'Chart indicator "VJ_Bayesian + OB TP" (the TradingView script ported to the app). Draws on '
   'the Charts page; its settings are edited there. Places no orders: TradingView alerts '
   'trade it through the webhook.'),
  ('mtf_trend', 'backtested', TRUE,
   'Multi-timeframe trend: 4h EMA 50/200 trend, 7m pullback entry (limit), stop beyond the '
   'pullback low (min 0.6%), ATR trailing stop after 1R, exit if the 4h trend turns. '
   'Backtest on 180 days of testnet mark prices, after costs: BTC +0.21R/trade over 165 '
   'trades (PF 1.35, max DD 16%), ETH +0.08R over 200 (PF 1.13, max DD 27%). '
   'Details: docs/strategies/mtf_trend.md. Live runner not built yet.')
ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description;
