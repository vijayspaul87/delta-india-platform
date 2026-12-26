# The quality book (2026-12-24)

(Since 2026-12-26 the members are Confluence with room, OB zones trailing and OB bands: see
tuning_2020_2026.md. What follows is how the first members were chosen.)

Asked: the app should take 1 or 2 good trades a day. Tested on Delta's 1m candles, BTCUSD
2024-12-19 to 2026-12-19 (the first 40 days warm the indicators up), R after fees and GST. The
settings were tuned on about the last 190 days, so the time before that is the honest test.

| | Before tuning (~500 days) | Last 190 days |
|---|---|---|
| MTF trend | 141 trades, **+0.14R**, PF 1.19 | 53, +0.56R, PF 1.88 |
| OB bands | 144, -0.03R | 51, +0.40R |
| OB zones (trailing) | 92, -0.20R | 40, +0.33R |
| OB zones (1:4 target) | 88, -0.15R | 38, +0.21R |
| All four, one position at a time | 242, **-0.17R**, drawdown 53R | 79, +0.15R |
| STRONG alerts (replayed) | 749, -0.09R | 266, -0.05R |

Club (confluence after a deep pullback), four half-year blocks: +0.90R (9 trades), +0.16R (18),
-0.06R (15), +0.59R (11): 53 trades, +0.31R.

(Later, 2026-12-26: on 2020 to 2023 MTF trend made -0.10R over 416 trades and Club 0.00R over 89, so
neither has an edge that lasts: docs/strategies/old_years.md.)

So the book is MTF trend and Club: about 2 to 3 trades a week, not 1 to 2 a day. Adding the others
adds trades and loses money outside the tuned period.

Limits: 53 Club trades prove little; MTF trend's +0.14R is thin and had a 17.7R drawdown. The STRONG
replay scores each closed 15m candle, without Claude's signal and with funding taken as not crowded,
so the live alerts can differ: they are paper-traded as `conviction` to find out. On gold (8 months)
STRONG alerts lost 0.15R a trade over 266 trades and nothing had enough winning trades to include.

## Does the tuner help? (2026-12-24)

Replayed at five dates 60 days apart (Feb to Oct 2026) for the four tuned strategies, from their
default settings: tune, then trade the next 60 days. Total R of those 60 days against leaving the
settings alone:

| | Changes made | Next 60 days, against no change |
|---|---|---|
| Last 180 days only (before) | 13 of 20 | -5.3R |
| Also better on older prices (now) | 10 of 20 | -6.6R |

Both are small against the spread of single results (+8R to -6R), so this shows neither harm nor
gain: tuning is not a proven source of profit. At the early dates only 60 to 120 days of older
prices existed; the server's check will have up to 18 months. The minimum gain on older prices
(+0.05R) was added after this replay and changes none of its results.

## Search for a third strategy (2026-12-24): none found

48 simple rules on BTCUSD: breakouts of 20 / 55 bars, RSI(2) dips, EMA 20 touches and squeezes (each
on 1h and 4h), the previous day's high / low, the first hour's range (00:00 and 14:00 UTC); each with
and without the 4h EMA 50 / 200 trend, with a trailing stop or a 2R target. Stop 2 ATR, taker fees,
GST and slippage in, funding left out. They were picked on the older ~515 days only (40+ trades,
+0.10R or more, positive in both halves), then tested once on the last 180 days, and on gold.

| Picked | Older prices | Last 180 days | Gold (8 months) |
|---|---|---|---|
| Squeeze 1h, 2R | 90 trades, +0.17R | 29, -0.09R | 35, -0.69R |
| Squeeze 1h with the 4h trend, 2R | 46, +0.24R | 18, -0.25R | 20, -0.77R |
| EMA 20 touch 4h, 2R | 82, +0.22R | 28, -0.61R | 36, -0.16R |
| EMA 20 touch 4h with the 4h trend, 2R | 59, +0.18R | 20, -0.55R | 26, +0.31R |
| 55-bar breakout 4h, trailing | 54, +0.11R | 18, +0.23R | 25, -0.11R |

Only the 55-bar 4h breakout stayed positive on BTC. One of five surviving is what luck alone would
give, it lost on gold and trades less than once a week, so it is not in the book. The last 180 days
are now used up for these rules: only new paper trades can test them again. All 1h and shorter
rules that trade often lost after fees: trading more is not the way to more profit here.
