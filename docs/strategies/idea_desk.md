# Claude's idea desk: the first batch and how far to trust a pass (2026-12-26)

Data: Delta BTCUSD 1m candles, 2024-12-19 to 2026-12-19. The first 45 days warm the indicators up,
505 days are the older prices, the last 180 days the exam. R after fees (taker in, maker at a target),
GST and 0.02% slippage per market fill. Funding is left out. The stop wins a 5m candle that touches
both.

## The first 42 ideas: 2 passed

| Passed | Older prices | Last 180 days |
|---|---|---|
| 4h EMA 10 retest, with the 4h and the day trend, 1.5 ATR stop, 5 ATR trail | 61 trades, +0.39R | 18, +0.41R |
| 1h EMA 50 retest, with the 4h and the day trend, 2.5 ATR stop, 8 ATR trail | 80, +0.34R | 34, +0.06R |

- Every pullback-to-the-average idea with a trend filter and a wide trail earned on the older prices
  (+0.30R to +0.65R), but three of the five that reached the exam failed it. The family looks better than
  the rest; the size of the gain is not known. t values are 1 to 1.5: not proof.
- Buying dips (RSI 2, stretched) and false breaks lost on the older prices, -0.08R to -0.25R. Runs past
  yesterday's low lost with a target (-0.28R); with a trail they earned +0.25R and failed the exam.
- Yesterday's high / low break: -0.10R to +0.29R, and what looked good failed the exam or the 25% check.
- The pattern table Claude gets showed no pattern with a clear 24 hour effect (largest t: 1.7).
- Gold has too little history on Delta (since 2026-04); the desk uses Bybit's from 2025 there.
- 24 of the 42 were written before the exam numbers of that batch were seen, 18 after. The rules asked
  for 40 / 10 trades at first and 50 / 15 now, because rarer ideas cannot be judged on paper in time.

## Luck

Random rules through the same gate: 2,042 drawn, 1,333 had too few trades, 700 failed and 9 passed:
about 1 in 80 of the 709 judged. Of the 25 that reached the exam, 9 passed it, about what a random
rule does (a third of them were above zero in that period). So the exam filters little, and with 12
ideas a night one passes by luck every week or so. That is why an idea only counts as proven after 30
paper trades, on prices nobody had seen, at +0.10R or more, t of 2 or more, and 95% sure by the test
below.

## The stricter test (2026-12-26)

`not_luck` is the Deflated Sharpe Ratio (Bailey and Lopez de Prado, 2014): the chance that a record is
better than the best of N worthless ideas would look. N is every idea ever put on paper (for the paper
record) or every idea with 50+ older trades (for the older prices). With one idea t 1.65 is enough;
with 10 it takes about t 3.2, with 50 about t 3.9. So proof takes longer than 30 trades: at +0.3R a
trade with a spread of 1.5R, about 250 trades with 10 ideas tried. That is the honest price of trying
many. The line "all ideas together" needs no such allowance: nothing was picked afterwards.

## Funding and open interest: 12 more ideas, 1 passed (2026-12-26)

Delta's hourly funding and open interest go back to November 2024 for BTC and April 2026 for gold. Gold's
funding hardly ever moves from 0.005%, so its rank says nothing; its open interest does move.

- Alone they told nothing about the next 24 hours of BTC (every t under 1).
- The 12 ideas were written before any result was seen and judged once. Passed: **1h breakout of 48
  bars, with the 4h trend, when open interest rose 5% in 24h** (54 older trades +0.17R; last 180 days 18
  at +0.31R). Without the open interest condition: +0.02R. After all ideas tried, 3% sure it is not luck.
- All four breakouts did better with "open interest up" than without. Check: the same rules with the
  open interest shifted to wrong dates, 100 times. The real dates beat 86 of them; funding "not
  crowded" beat 71 and "positions closed" 73. A hint for new money, nothing more.
