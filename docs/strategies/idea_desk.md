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
paper trades, on prices nobody had seen, at +0.10R or more and t of 2 or more. Even then, with many
ideas tried, some proven ones will be luck.
