# STRONG alerts on the 4h chart, and what learning from results can do (2026-12-27)

Owner: count how often the ideas were right, failed or were missed, let that decide the strong buy and
sell signals, and check whether steadier timeframes are better.

Prices: Delta 1m candles (BTC two years, gold eight months) and Bybit's for bitcoin June 2020 to
November 2023. After fees with GST, 0.02% slippage per market fill and funding; one trade at a time.

## 1. The STRONG rule with other exits
The score itself (4h, 1h, 15m trend and the 24h level) without Claude's point, funding counted as fine.
All versions were written down before any result was seen.

| | BTC 2020-23 | BTC last 2 years | Gold | All (t) |
|---|---|---|---|---|
| **Before: stop 1.5 ATR(1h), 2R, 48 h** | -0.05R x 1,532 | -0.11R x 852 | -0.43R x 287 | **-0.11R (-3.9)** |
| Stop 1.5 ATR(4h), 2R | +0.02R x 492 | +0.03R x 281 | +0.02R x 72 | +0.03R (0.5) |
| **Now: stop 1.5 ATR(4h), trail 5 ATR(4h) from +1R** | +0.25R x 181 | +0.32R x 95 | +0.62R x 22 | **+0.30R (1.7)** |
| The same, only with the day trend | +0.15R x 119 | +0.22R x 69 | +0.47R x 15 | +0.20R (1.0) |
| 4h dip to EMA 10 in both trends, trail | +0.14R x 113 | +0.37R x 66 | +0.13R x 15 | +0.22R (1.1) |

- Not proven: t 1.7 with six versions tried. About 1 trade in 4 wins; a few big ones pay for the rest,
  so expect long losing runs. On bitcoin it was one trade in 7 to 8 days.
- The entry matters little: any 4h close with both trends made +0.21R with the same exits (overlapping
  draws), but lost on gold (-0.24R). The gain comes from the trend, the wide stop and letting it run.

## 2. The same pullback rule per timeframe (all prices together, trail 5 ATR)
15m -0.29R, 30m -0.14R, 1h -0.01R, 4h +0.42R (t 1.9, 260 trades), day +0.35R (70 trades). The slower the
chart, the smaller the fees are against the stop. Gold is thin on the slow ones (20 and 6 trades).

## 3. Choosing ideas by their past results
Walked forward over the eight idea groups with room: at every idea only finished results were known, and
only kinds with a good recent record were followed (90, 180 or 365 days; three thresholds).
- Nine settings, 2020-23: between -0.09R and +0.13R, no better than random entries on the same side.
  Skipping by record did beat taking everything there (-0.05R) and in 2025-26 (-0.10R).
- Sorted by the learned score, the best quarter did no better than the worst in either bitcoin period.

So results are used one way (engine/analysis/alertlearn.py): a kind that loses is held back; a good
record never makes an alert stronger. A lesson from Claude's research must also hold on calls made after
it was found.

## 4. Letting the 1h chart signal when the 4h has not turned yet (2026-12-28)
Owner: the 4h can still show a trend after things have reversed; can the 1h give the signal then?
Rules were written down before any result. Same prices plus ETH as a check, same costs, one at a time.
A turn = the 1h and 15m trends (price, EMA 20, EMA 50 in order) both on the new side.

| R per trade | BTC 2020-23 | BTC last 2 years | Gold | ETH | BTC + gold (t) |
|---|---|---|---|---|---|
| **STRONG as now** | +0.20 | +0.28 | +0.52 | +0.13 | **+0.26 (1.6)** |
| 1h turned, 4h still opposite, 4h exits | -0.10 | +0.13 | -0.54 | +0.15 | -0.10 (-0.5) |
| the same, 1h exits | -0.43 | -0.37 | -0.76 | +0.11 | -0.46 (-3.7) |
| 1h turned, 4h mixed, 4h exits | -0.11 | -0.29 | +0.16 | +0.29 | -0.14 (-1.0) |
| the same, 1h exits | -0.04 | -0.17 | -0.40 | +0.14 | -0.12 (-1.2) |
| any 1h turn, 4h ignored, 4h exits | +0.35 | -0.01 | +0.21 | +0.16 | +0.21 (1.3) |
| STRONG, but leave when the 1h turns against it | +0.04 | +0.12 | -0.17 | +0.05 | +0.04 (0.5) |
| STRONG + 1h turns with the 4h opposite, one book | +0.10 | +0.13 | +0.36 | +0.14 | +0.13 (0.9) |
| STRONG + 1h turns with the 4h mixed, one book | +0.34 | +0.11 | +0.39 | +0.32 | +0.27 (1.6) |

- A 1h turn against the 4h trend is not a signal, and leaving a STRONG on it gives most of the gain back.
- In the replay the 1h agreed with every STRONG taken. The app's score can also reach 5 without the 1h
  (4h 2, 15m 1, Claude 1, funding 1, level 1); that case was never tested, so since
  2026-12-28 it is a WAIT until the 1h agrees.
- Random entries on the same side within a week, with the same exits, did as well as STRONG (+0.3R): the
  trend and the exits earn, not the exact moment.

## 5. The 1h as the main trend instead of the 4h (2026-12-28)
STRONG one step faster: the 1h trend is required; 15m, 5m and the 24h level add the points. Rules
written down first; prices and costs as in section 4.

| R per trade | BTC 2020-23 | BTC last 2 years | Gold | ETH | BTC + gold (t) |
|---|---|---|---|---|---|
| **STRONG as now (4h)** | +0.20 | +0.28 | +0.52 | +0.13 | **+0.26 (1.6) x 324** |
| 1h trend, 1h stop and trail | +0.01 | -0.14 | -0.22 | -0.03 | -0.06 (-0.9) x 1,490 |
| 1h trend, 4h stop and trail | +0.34 | +0.03 | +0.16 | +0.24 | +0.22 (1.4) x 397 |
| the same, only when the 4h is not against it | +0.37 | +0.03 | +0.08 | +0.19 | +0.22 (1.4) x 396 |

The 1h as the main trend is not better. With the 1h's own stop it loses in every recent market; with the 4h
stop it is about level overall, but near zero on the last two years of BTC. Kept: 4h.
