# The quality book (2026-12-24)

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

So the book is MTF trend and Club: about 2 to 3 trades a week, not 1 to 2 a day. Adding the others
adds trades and loses money outside the tuned period.

Limits: 53 Club trades prove little; MTF trend's +0.14R is thin and had a 17.7R drawdown. The STRONG
replay scores each closed 15m candle, without Claude's signal and with funding taken as not crowded,
so the live alerts can differ: they are paper-traded as `conviction` to find out. On gold (8 months)
STRONG alerts lost 0.15R a trade over 266 trades and nothing had enough winning trades to include.
