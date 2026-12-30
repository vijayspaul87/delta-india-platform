# The bots on 2020 to 2023 (2026-12-26)

Every strategy of the app with its default settings, through the lab's own backtests, on Bybit's 1m
bitcoin candles from June 2020 to November 2023 (engine/scripts/old_years.py). R a trade after fees,
GST and slippage; funding is left out. No strategy was tuned on these years.

| Strategy | Trades | R a trade | t | 2020 | 2021 | 2022 | 2023 | |
|---|---|---|---|---|---|---|---|---|
| OB zones (7m, trailing; now) | 233 | +0.00 | +0.0 | -0.37 | -0.17 | -0.19 | +0.68 | nothing either way |
| OB zones (3m, trailing; until 2026-12-30) | 250 | +0.26 | +0.9 | +0.29 | -0.22 | +0.34 | +0.57 | earned, not proven |
| OB bands (vj_bayes_ob) | 360 | +0.18 | +0.9 | +0.40 | +0.38 | +0.23 | -0.23 | earned, not proven |
| Club: confluence after a deep pullback (2R) | 89 | -0.00 | -0.0 | -0.20 | +0.24 | +0.20 | -0.11 | nothing either way |
| Smart money 4h (2R) | 264 | -0.09 | -1.2 | +0.18 | -0.13 | +0.01 | -0.33 | lost overall |
| MTF trend | 416 | -0.10 | -0.6 | -0.02 | -0.21 | -0.25 | +0.12 | lost overall |
| OB zones (3m, fixed 1:4 target) | 245 | -0.13 | -1.0 | -0.16 | -0.17 | -0.09 | -0.14 | lost overall |
| Confluence STRONG (2R) | 137 | -0.14 | -1.4 | -0.26 | -0.11 | +0.24 | -0.39 | lost overall |
| Smart money 1h with the 4h trend (2R) | 776 | -0.16 | -3.8 | -0.18 | -0.14 | -0.13 | -0.20 | lost every year |
| Smart money 1h (2R) | 1064 | -0.18 | -5.2 | -0.15 | -0.15 | -0.19 | -0.25 | lost every year |
| Confluence (30m, 2R) | 523 | -0.20 | -3.8 | -0.21 | -0.21 | -0.10 | -0.26 | lost every year |
| Missed: false break (2R) | 632 | -0.20 | -4.2 | -0.17 | -0.17 | -0.16 | -0.30 | lost every year |
| Missed: retest (2R) | 1194 | -0.20 | -6.0 | -0.07 | -0.17 | -0.22 | -0.32 | lost every year |
| Missed: near miss (2R) | 621 | -0.21 | -4.7 | -0.31 | -0.19 | -0.23 | -0.17 | lost every year |
| Missed: trend reversal (2R) | 890 | -0.23 | -5.8 | -0.28 | -0.17 | -0.31 | -0.18 | lost every year |
| Autopilot (paper: BTC, gold) | 846 | -0.23 | -5.1 | -0.18 | -0.22 | -0.22 | -0.29 | lost every year |
| Smart money 15m (2R) | 4966 | -0.38 | -21.6 | -0.40 | -0.19 | -0.41 | -0.58 | lost every year |
| FRVP POC retest (2R) | 2032 | -0.39 | -14.3 | -0.52 | -0.31 | -0.36 | -0.42 | lost every year |

- What lost in every year lost over hundreds or thousands of trades: that is a missing edge plus fees,
  not a bad patch.
- What earned (OB zones with the trail, OB bands) has t under 1: it may be luck. OB zones made -0.20R
  on the ~500 days before its tuning in 2025-26 (quality_book.md).
- Limits: the server's own settings can differ from the defaults (the paper tuner and the owner change
  them); the autopilot row uses its default exits; the live alerts see things a replay cannot (news,
  Claude's veto). Bitcoin only: gold has no prices from those years here.
- For comparison, on the same years after funding too: Claude's two price ideas on paper made +0.32R x 148
  and +0.30R x 176 (idea_desk.md). They trade 3 to 4 times a month each, with a wide trail in the trend.
