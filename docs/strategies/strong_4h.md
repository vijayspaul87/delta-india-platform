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

## 6. The other things on the chart as extra conditions for STRONG (2026-12-28)
Owner: "can we combine multiple indicators and other things which we have in chart to predict buy or sell signals".
Ideas (the first STRONG of each 4h candle), exits and costs as in calm_month.md. All 13 rules and the pass mark were
written down before any result: better in both price sets, and luck (the same share of ideas, shifted in time) as good
in at most 5 % of tries. Known = bitcoin 2020-23 and two years to 2026, gold. New = bitcoin Dec 2023 - Dec 2024, ether,
solana. Everything is judged on closed candles.

| STRONG only when... | All prices (trades) | Known | New | Luck does as well |
|---|---|---|---|---|
| **no extra condition** | **+0.20R (873)** | +0.23R | +0.18R | - |
| entry inside the 3-day value area | +0.09R (772) | +0.12R | +0.07R | 99 % |
| entry on the cheap half of it | +0.20R (279) | +0.26R | +0.16R | 40 % |
| FRVP 1 POC behind the trade | +0.20R (871) | +0.23R | +0.19R | 37 % |
| a yellow FRVP gap within 1 ATR(4h) ahead | +0.19R (820) | +0.25R | +0.15R | 56 % |
| 4h MACD on its side | +0.22R (856) | +0.29R | +0.17R | 19 % |
| 1h MACD on its side | +0.20R (857) | +0.17R | +0.22R | 58 % |
| 1h RSI not stretched | +0.18R (860) | +0.23R | +0.15R | 91 % |
| no opposing 30m zone within 1 ATR(4h) | +0.15R (747) | +0.17R | +0.14R | 81 % |
| at an own-side 30m zone | +0.06R (204) | +0.03R | +0.10R | 68 % |
| 1h structure (SMC) on its side | +0.21R (864) | +0.25R | +0.18R | 26 % |
| at least 6 of these 10 | +0.21R (816) | +0.27R | +0.17R | 31 % |
| at least 7 of these 10 | +0.15R (609) | +0.13R | +0.17R | 66 % |
| small trees learn which answers matter | +0.11R (786), +0.19R without them | +0.10R | +0.12R | 99 % |

- **None passes.** Asking for more agreement (7 of 10) was no better than 6. The value area, which helped the 30m zone bots,
  hurts here: a trend trade often starts outside the range.
- The check works: a planted edge came out at +0.64R (luck 0 %), three coin flips between +0.16R and +0.25R.
- The trade counts hardly fall because a refused idea is usually followed by an accepted one hours later: this mostly
  moves the entry, and as in section 4 the exact entry matters little.
- So the score stays as it is. Don't add these as points; the calm month is still the only filter worth its paper test.

## 7. Better entries, and switching sides when the 4h trend reverses (2026-12-31)
Owner: "sell below and buy top in the favour of trend; if there is trend reversal then the signals in reversal direction". Rules
and pass mark written down first (better in total and per trade, worst run not deeper); prices and costs as in section 4.

| R per trade | BTC 2020-23 | BTC last 2 years | Gold | ETH | BTC + gold (t) | Total | Worst run |
|---|---|---|---|---|---|---|---|
| **STRONG as now** | +0.20 | +0.28 | +0.52 | +0.13 | **+0.26 (1.6) x 324** | **+84R** | -19R |
| leave when the 4h trend turns against it | +0.11 | +0.22 | +0.12 | +0.14 | +0.15 (1.1) | +60R | -17R |
| leave and turn round on a STRONG of the other side | +0.11 | +0.23 | +0.11 | +0.14 | +0.15 (1.1) | +60R | -17R |
| wait up to 24 h for a price 0.5 ATR(4h) better | +0.29 | +0.15 | +0.06 | +0.13 | +0.21 (1.2) | +70R | -30R |
| the same, 1 ATR better | +0.27 | +0.44 | -0.16 | +0.09 | +0.28 (1.6) | +79R | -20R |
| enter only after 0.5 ATR more with the trend | +0.20 | +0.07 | +0.04 | +0.12 | +0.14 (0.9) | +47R | -21R |
| 0.5 ATR better, and turn round | +0.24 | +0.21 | -0.01 | +0.14 | +0.20 (1.3) | +76R | -17R |
| 0.5 ATR more, and turn round | +0.12 | +0.10 | +0.05 | +0.11 | +0.11 (0.8) | +42R | -17R |

None passes. A 4h turn against a running trade is often a dip the trade survives; turning round pays the costs twice and gives up
some of the big winners. The reversal is still traded: once the old stop is hit, the next STRONG can be the other side. No change.

## 8. A second chance to enter a STRONG that already runs (2026-12-31)
Owner: "if I have missed the trade in the direction, can I get other signals in the trend to enter again". Rules and pass mark
written down first: at least the STRONG's own R per trade on BTC + gold, above zero in three of four markets, and better than
simply joining late. Every entry is a new trade with its own 1.5 ATR(4h) stop and 5 ATR trail, 4 h or more after the STRONG, with the
4h trend still on its side.

| R per trade (trades) | BTC 2020-23 | BTC last 2 years | Gold | ETH | BTC + gold (t) | Worst run |
|---|---|---|---|---|---|---|
| the STRONG itself | +0.20 (194) | +0.28 (98) | +0.52 (32) | +0.13 (201) | +0.26 (1.6) | -19R |
| **1h trend lost and back, first time** | +0.38 (127) | +0.13 (69) | +0.42 (22) | +0.20 (132) | **+0.31 (1.6)** | -18R |
| the same, every time | +0.12 (166) | +0.19 (110) | +0.25 (35) | +0.09 (172) | +0.16 (1.0) | -36R |
| back at the 4h EMA 20, first time | +0.05 (113) | -0.02 (62) | +0.84 (17) | +0.30 (107) | +0.10 (0.5) | -18R |
| the same, every time | -0.07 (162) | +0.09 (101) | +0.58 (26) | +0.14 (138) | +0.04 (0.3) | -35R |
| joining 24 h late at any price | +0.50 (126) | -0.04 (64) | +0.18 (19) | +0.32 (118) | +0.30 (1.5) | -19R |

The first dip passes, but only just: it is as good as the STRONG and no better than joining a day late (+0.31 against +0.30), which
says the running trend matters more than the exact entry. Not proven (t 1.6). About 7 of 10 STRONG trades had one.
