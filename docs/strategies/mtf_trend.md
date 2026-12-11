# Strategy research: multi-timeframe trend ("mtf_trend")

Status: **research only** (2026-12-11). Nothing trades automatically yet.

## Idea (owner)

Confirm the trend on a higher timeframe, re-read at the start of each hour, then drop to a
lower timeframe (3m or 7m) to place orders: (1) in the trend, (2) on a confirmed trend
reversal, (3) on a break of structure (BOS) with confirmation.

## What was built

- `engine/strategies/ta.py`: Pine-style series helpers, midnight-UTC resampling.
- `engine/strategies/bayes.py`: the owner's TradingView indicator in Python, identical bar for
  bar to the chart's port (shared fixture test).
- `engine/strategies/structure.py`: confirmed swings, BOS and CHoCH, no look-ahead.
- `engine/strategies/mtf.py`: higher-timeframe trend (EMA, Bayesian or both) and three
  lower-timeframe setups: **pullback** (dip to the slow EMA, bullish close back above the fast
  EMA), **reversal** (fresh higher-timeframe flip + lower-timeframe CHoCH), **bos_retest**
  (BOS, retest of the broken level that holds). A test proves signals never change when newer
  bars arrive (safe to run live).
- `engine/backtest/sim.py`: next-bar fills, limit (maker) or market (taker + slippage)
  entries, stop-first when a bar hits both, fees with 18% GST, fixed-target, break-even and
  ATR-trailing exits, exit on higher-timeframe flip, fixed-risk sizing.
- `engine/scripts/backtest_mtf.py`: run it on downloaded or stored 1m candles.

## Data

180 days (2026-06-14 to 2026-12-11) of Delta India **testnet** 1m candles, BTCUSD and ETHUSD,
both traded and **mark** price. Traded testnet candles have unrealistic spikes (thin book):
fake wicks make trailing stops look far better than possible (+0.8R/trade). **Mark price is
used as the honest test**, and stops should trigger on mark price live. Costs: taker 0.05%,
maker 0.02%, +18% GST, 0.02% slippage on market and stop fills. Risk 1% of the starting
equity per trade. Choices were made on the first 120 days (in-sample) and checked on the
last 60 (out-of-sample).

## Findings

1. **The 1h trend has no predictive power here.** After a 1h up/down reading (EMA, the
   Bayesian indicator or both), price moved that way over the next 1/4/12 hours 48–52% of the
   time. Entries timed on 3m/7m under a 1h filter lost money even before costs.
2. **On 3m, costs dominate.** A typical 3m stop is ~0.1% of price; a round trip costs
   ~0.12–0.16%. Stops are now at least 0.6% of price.
3. **The 4h trend carries signal** (EMA 50/200: 4h downtrend readings were followed by lower
   prices two days later 60% of the time, -1.7% on average; partly the falling market).
4. **Candidate:** 4h EMA 50/200 trend → 7m pullback → limit entry at the signal close → stop
   beyond the pullback low (min 0.6% of price) → no fixed target, trail at 6× 7m ATR once 1R
   in profit → exit if the 4h trend turns.

| Market (mark price) | Trades | Win % | Avg R after costs | Profit factor | Return | Max DD |
|---|---|---|---|---|---|---|
| BTCUSD, first 120 days | 92 | 42 | +0.17 | 1.30 | +15.7% | 7.4% |
| BTCUSD, last 60 days | 73 | 34 | +0.25 | 1.41 | +18.6% | 13.2% |
| ETHUSD (never tuned on), all | 200 | 36 | +0.08 | 1.13 | +16.6% | 26.6% |
| ETHUSD, first 120 days | 115 | 31 | -0.05 | 0.92 | -6.2% | 21.5% |
| ETHUSD, last 60 days | 85 | 41 | +0.27 | 1.45 | +22.8% | 8.9% |

   Neighbouring settings are mostly positive too (15m entries were stronger on ETH, +0.39R in
   both halves). BOS-retest entries were marginal; reversals too rare to judge.
5. **Most of the profit came from shorts** (both coins) in a mostly falling period. Longs were
   +0.13R on BTC and -0.05R on ETH.

## Order-block bands (owner request, strategy `ob_bands`)

Setup `ob_retest`: in the trend's direction, price comes back into the newest unbroken
order-block band of the owner's indicator and is rejected (uptrend: wick into a demand band, bullish
close above it; downtrend: wick into a supply band, bearish close below it). Stop beyond the
band, one trade per band. Trend either from the 4h filter or from the Bayesian indicator on
the entry timeframe (`trend_source = ltf_bayes`, like the indicator's candle colours).

Consistent on both coins, both halves, no per-coin tuning: **trend from the Bayesian indicator
on 15m, bands on 15m, min stop 0.6%, limit entry, trail 6x ATR after 1R**:

| Market (mark price) | Trades | Avg R after costs | Profit factor | Return | Max DD | First 120 d | Last 60 d |
|---|---|---|---|---|---|---|---|
| BTCUSD | 86 | +0.41 | 1.69 | +35.1% | 11.6% | +0.43 | +0.37 |
| ETHUSD | 95 | +0.14 | 1.20 | +13.3% | 15.3% | +0.01 | +0.35 |

The same idea on 7m (the owner's TradingView timeframe) and 3m lost money after costs. With
the 4h trend instead, BTC was negative in the first 120 days while ETH was strong: less
consistent. Registered as strategy `ob_bands` with these defaults (symbol BTCUSD: stop the
TradingView alerts on BTCUSD before running both, or move one to another symbol).

## Caveats

One 180-day period in one market regime; ~165–200 trades per coin is a small sample (the
edge is roughly 1.5–2 standard errors). Drawdowns of 15–27% at 1% risk per trade. Testnet
fills and liquidity differ from production. Treat this as "worth paper-trading", not proven.

## Reproduce

```bash
uv run python -m engine.scripts.backtest_mtf --json BTCUSD_mark_1m.json
uv run python -m engine.scripts.backtest_mtf --db --symbol BTCUSD --days 180 --ltf 15
```

(1m candles from `GET /v2/history/candles?symbol=MARK:BTCUSD&resolution=1m` on the testnet
API, oldest first, or the candles table.)

## Running it from the app

Strategies page → a strategy's **Start** (asks for your code): state becomes *paper* (testnet)
and the strategy runner trades it with its saved settings. The card shows what it is doing
(flat, entry order, long/short with its stop); **Settings → Activity** lists every signal,
entry, fill, trailing move, exit and skip (with the reason). **Pause** never asks for a code;
a position it already holds keeps its exchange stop and is still managed until it closes.
Start it with `bash scripts/local.sh trading-up` running (the runner is one of the trading
agents). One strategy per symbol; keep TradingView alerts on a different symbol.

## Next

Stage 2: run the same `evaluate()` live in a strategy runner (orders go Risk → Execution as
intents with origin `strategy:mtf_trend`), paper-traded on testnet with a small size, its
signals and trades shown in the app next to the TradingView webhook orders.
