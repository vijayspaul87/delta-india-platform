# A confirmation step for STRONG (2026-12-31)

Owner: on 30 December the BUY at 48,862.5 (stop 48,042.5) went down to about 48,160 before it rallied. Wait for closed 7m candles to
agree, cancel otherwise, put the stop below the low since the signal, and show the results before anything is replaced.

Rules, written down before the first result:
- **WATCH**: a STRONG signal comes (price P, stop S). **BUY**: a closed 7m candle ends above P with EMA 13 > 20 > 50 > 150, EMA 50 rising
  and RSI 14 > 60. **CANCELLED**: S trades first, or N closed candles pass (30, 60, 90). SELL is the mirror image (RSI < 40).
- New stop 0.02 % beyond the lowest low since the WATCH. Exit as STRONG: the stop follows 5 ATR(4h) behind the best price.
- 7m candles on the chart's grid (from 00:00 UTC), stops on 1m prices. Fees 0.05 % + GST and 0.02 % slippage per fill, plus funding.
- BTC Dec 2024 to Dec 2026 and gold Apr to Dec 2026 from Delta; BTC Jun 2020 to Nov 2023 from Bybit; ETH as a check.

The first run counted 7m candles from another start than the chart's; the numbers here are from the corrected run. Both said the same.

| BTC (both periods) + gold | Trades | Win rate | R per trade | Net | Worst run | Without the best 3 trades |
|---|---|---|---|---|---|---|
| **STRONG as now** | 324 | 25 % | **+0.26** | **+83.8R** | -19.4R | +37.8R |
| Confirmed, 30 candles | 252 | 6 % | -0.02 | -6.0R | -137.2R | -222.9R |
| Confirmed, 60 candles | 269 | 6 % | -0.10 | -26.5R | -144.7R | -243.4R |
| Confirmed, 90 candles | 275 | 6 % | -0.11 | -29.6R | -144.7R | -246.5R |

| Net per market (R; points for a fixed size) | STRONG | 30 | 60 | 90 |
|---|---|---|---|---|
| BTC 2020-23 | +39.5; +20,811 | +46.9; -9,899 | +31.5; -22,376 | +28.4; -23,785 |
| BTC last 2 years | +27.7; +26,810 | -31.1; -3,083 | -33.6; -5,157 | -33.6; -5,157 |
| Gold 8 months | +16.6; +670 | -21.7; -19 | -24.4; -78 | -24.4; -78 |
| ETH (check) | +25.5; +1,590 | -20.1; -311 | -25.4; -539 | -18.6; +117 |

- **Moves missed** (30 / 60 / 90 candles; BTC + gold): of 80 STRONG winners 9 / 7 / 5 were never entered, 4 / 3 / 2 of them big ones
  (over 2R, worth 21.6 / 18.2 / 14.8R). Of 244 losers 63 / 48 / 44 were avoided.
- **The stop is what breaks it.** The low since the signal is usually only 0.2 to 0.5 % away, against 1 to 2.5 % for STRONG's stop. A
  normal wobble hits it, and fees and slippage (about 0.16 % in and out) eat a third to three quarters of the risk.
- Starting a new WATCH after every cancel, instead of one per STRONG alert, is worse still (-418R to -773R).

**Added after seeing the results, so weaker evidence:** the same confirmation with the signal's own stop kept.

| BTC + gold | Trades | Win rate | R per trade (t) | Net | Worst run |
|---|---|---|---|---|---|
| 30 candles | 252 | 27 % | +0.31 (1.8) | +77.9R | -16.3R |
| 60 candles | 269 | 26 % | +0.25 (1.5) | +66.2R | -16.0R |
| 90 candles | 275 | 26 % | +0.24 (1.5) | +66.2R | -16.0R |

About as good as STRONG with fewer trades: not clearly better, not proven. On ETH it made less (+18.5R against +25.5R).

**The trade that started this**, on Delta's prices, with the signal between about 21:00 and 21:30 India time: 30 candles cancels it and
misses the rally to 51,720; 60 or 90 buys at 48,882 at 03:33 with the stop at 48,153. STRONG's own stop was never touched.

## What runs

`engine/analysis/confirm.py`, beside STRONG. Owner, after seeing these results (31 December): keep the **original stop**, show the signals
on the chart and send them to the phone. So it is the last table's version that runs (30 candles, RSI 60; both are set on the chart).

- Confirmed: "✅ BUY" on the 7m candle that closed, and an alert to the phone and Mattermost named a paper test, with entry, stop and
  exit plan; it says so when you are in that symbol already. Its end is sent too. A WATCH or a cancel only shows in the box on the chart.
- A confirmation older than 30 minutes (the server was off) is not sent.
- It places nothing: no bot, order, risk check or kill switch reads it.

With the first rule (stop at the low) its decisions were the same as this backtest's on all 130 old signals compared. The moment and price of
the entry did not change since; only the stop did.
