# Trend zones: order-block retests in the 4h trend (research, 2026-12-13)

OB bands (`ob_bands`) rebuilt for BTC: **30m order-block zones**, **trend from the 4h EMA
50/200** instead of the Bayesian indicator, the same retest entry and the same trailing exit.
Runs on the platform as `ob_bands` with four settings changed (below), and on TradingView as
`docs/tradingview/trend-zones.pine`.

## Rules
- **Trend:** 4h EMA 50 > EMA 200 and 4h close > EMA 200 → longs only; mirrored → shorts only;
  otherwise no trades. From the last closed 4h bar.
- **Zones:** order blocks on 30m candles (the owner's indicator logic, swing look-back 14); the
  newest unbroken zone on each side, each zone traded once, ignored after 300 bars.
- **Entry:** a candle in the trend direction dips into the zone and closes back out of it (long:
  low ≤ zone top, close > zone top, low not more than 0.5 ATR under the zone).
- **Stop:** beyond the zone + 0.25 ATR; at least 0.5 ATR and 0.6 % of price; skip if wider than
  4 ATR.
- **Exit:** no fixed target. From +1R a trailing stop 6 ATR behind the best price; out when the
  4h trend turns against the trade.

## Evidence (testnet mark price, 1m candles, 180 days to 2026-12-13, fees and slippage in)
Backtester: `engine/backtest` (`run_backtest`), 1 % risk per trade; quarters are 45 days each.

| BTCUSD | Trades | Avg R | PF | Max DD | Return | Quarters (avg R) |
|---|---|---|---|---|---|---|
| OB bands as shipped, 7m | 168 | −0.14 | 0.78 | 44.5 % | −22.6 % | −0.24, −0.42, −0.39, +0.40 |
| OB bands as shipped, 15m | 89 | +0.37 | 1.61 | 11.6 % | +32.7 % | −0.14, +1.32, −0.05, +0.50 |
| 7m + 4h EMA trend | 144 | +0.18 | 1.28 | 16.1 % | +25.3 % | −0.24, −0.11, +0.04, +0.64 |
| **Trend zones (30m + 4h EMA)** | **38** | **+1.51** | **4.20** | **3.1 %** | **+57.3 %** | **+1.98, +2.43, +0.82, +0.98** |

Neighbouring settings (all on BTC): 20m zones +0.49R, 45m +1.48R, 60m +3.14R; 2h trend
+1.02R, 6h +1.39R; look-back 10 +1.13R, 20 +1.51R; trail 4 ATR +1.13R, 8 ATR +1.73R; market
entry +1.40R. Fixed 2R target instead of trailing: +0.26R (the trailing exit is the edge). EMA
30/100 instead of 50/200: +0.17R.

Other ideas tested on 7m, none better than the trend filter: fresher zones, wider trail,
break-even at 1R, fixed 2R, market entry, adding the pullback setup, a stricter Bayesian margin,
1h EMA or 4h Bayesian trend.

**Out of market (ETHUSD, never tuned on):** as shipped 7m −0.10R (PF 0.85, DD 32.8 %); trend
zones 30m −0.05R (PF 0.92); 20m +0.78R; 60m +1.24R; trail 4 / 8 +0.07 / +0.13R; look-back 10
+0.19R. Better than as shipped almost everywhere, but small and patchy: part of BTC's result is
BTC-specific.

**Caveats:** 38 BTC trades in 6 months (1–2 a week), so long losing runs are normal; testnet
mark price follows the real index but is not the traded price; one market regime. Paper first.

## Run it on the platform (paper)
1. The server needs about 33 days of 1m candles for the 4h EMA 200 (the runner skips entries
   and says so until then). As `tradearena` in the app folder:
   `docker compose -f infra/docker-compose.yml --env-file .env run --rm market_data python -m engine.scripts.backfill_candles --symbols BTCUSD --resolutions 1m --days 45 --mark`
2. App → Strategies → OB bands → Settings: Symbol **BTCUSD**, Entry timeframe **30m**, Trend
   read from **Trend timeframe**, Trend timeframe **4h**, Trend from **EMA cross** (50 / 200).
   Save, Paper, Start.
3. Compare after 3–4 weeks (6–8 trades) in the weekly report; live only at small size and only
   if clearly positive.

## TradingView
`docs/tradingview/trend-zones.pine` (Pine v6 strategy) on a **30m BTC chart**. TradingView's
Strategy Tester shows its own backtest (sized at 1 % of equity). For webhook alerts to the
platform: fill the private inputs (webhook secret, $ risk per trade on Delta), then one alert on
the strategy, condition "Order fills only", message `{{strategy.order.alert_message}}`, Webhook
URL = the TradingView webhook from Settings → TradingView webhooks. Entries send `long` / `short`
with the stop-loss and a far (10R) take-profit, so the app does not add a near one from the
Risk page; the trailing stop and the trend flip send `exit_long` / `exit_short`. Don't run the
webhook alerts and the platform's paper / live strategy on BTCUSD at the same time (one net
position per symbol).

Reproduce: download 1m mark candles (`/v2/history/candles?symbol=MARK:BTCUSD&resolution=1m`
on the testnet), then `uv run python -m engine.scripts.backtest_mtf --json candles.json --ltf 30
--htf 240 --params '{"trend_source": "htf", "htf_mode": "ema", "setups": ["ob_retest"]}'`.
