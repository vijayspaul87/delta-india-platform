# MACD crosses (2026-12-28)

The chart's MACD pane (EMA 12 - EMA 26, signal = simple average of 9, as in TradingView's
CM_Ult_MacD_MTF). Tested: enter at the close of the candle where the MACD crosses its signal line, leave at
the next opposite cross. % of the price per trade, after 0.128 % costs (taker both ways, GST, a little slippage),
without funding. BTC Apr 2020 - Dec 2026 (Bybit, then Delta), gold Apr 2025 - Dec 2026 (Bybit XAUT).
"Random" = entries at random times with the same side and hold.

| | Trades | Win | Before fees | After fees | Random, after fees | Only with the 4h trend, after fees |
|---|---|---|---|---|---|---|
| BTC 5m | 58,574 | 24 % | -0.009 % | -0.137 % | -0.128 % | -0.134 % |
| BTC 7m | 41,443 | 25 % | -0.003 % | -0.131 % | -0.129 % | -0.127 % |
| BTC 15m | 18,926 | 28 % | -0.002 % | -0.130 % | -0.126 % | -0.116 % |
| BTC 1h | 4,600 | 33 % | +0.053 % | -0.075 % | -0.132 % | -0.015 % |
| BTC 4h | 1,164 | 34 % | +0.012 % | -0.116 % | -0.145 % | +0.101 % (605, t +0.6: could be luck) |
| Gold 5m | 15,129 | 16 % | -0.000 % | -0.128 % | -0.128 % | -0.126 % |
| Gold 7m | 11,024 | 17 % | -0.005 % | -0.133 % | -0.127 % | -0.129 % |
| Gold 15m | 5,255 | 20 % | -0.007 % | -0.135 % | -0.128 % | -0.127 % |
| Gold 1h | 1,212 | 26 % | -0.023 % | -0.151 % | -0.124 % | -0.105 % |
| Gold 4h | 274 | 34 % | +0.086 % | -0.042 % | -0.135 % | +0.066 % (136, t +0.4: could be luck) |

On 5m to 15m a cross is worth nothing before fees and loses the fees. On 1h and 4h it is a little better with the
4h trend, not proven. So it is drawn and Jarvis can read it, but no alert, score or bot uses it.
