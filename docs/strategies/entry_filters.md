# Entry filters and exit rules asked for by the reviews (2026-12-26)

Jarvis's build list (ideas 13, 16, 17, 19, 20, 23, 24, 27, 28) asked for the same few rules again
and again. Each was replayed on Delta prices with fees and GST: BTCUSD Jan 2025 to Dec 2026
("older" = before the last 180 days), gold from May 2026 (hardly any older prices). R per trade.

## Exits on the four chart strategies (BTCUSD)

| Strategy | Rule | Older | Last 180 days |
|---|---|---|---|
| MTF trend | as is (break-even at +2R, trail) | +0.16 (140) | +0.57 (52) |
| | break-even at +1R | +0.16 | +0.32 |
| | break-even at +1R, lock +2R at +3R | +0.10 | +0.09 |
| OB bands | as is | -0.03 (144) | +0.43 (50) |
| | break-even at +1R | -0.07 | +0.45 |
| OB zones 3m | as is | -0.21 (93) | +0.37 (39) |
| | break-even at +1R | -0.20 | +0.24 |
| OB zones 1:4 | as is | -0.16 (89) | +0.24 (37) |
| | break-even at +1R | -0.28 | +0.17 |

A trend strategy lives on a few big winners; an early break-even or lock cuts exactly those.
Exception, too small to act on: OB bands with only the lock (+2R at +3R) made +0.05 / +0.46. A gain
of 0.03 to 0.08R over 50 to 146 trades is within chance.

## Entry filters on the same four strategies (older / last 180 days)

| Strategy | As is | Near a zone | With room | No tight stop |
|---|---|---|---|---|
| MTF trend | +0.16 / +0.57 | -0.16 / +1.71 (23 / 17 trades) | +0.17 / +0.80 | +0.17 / +0.60 |
| OB bands | -0.03 / +0.43 | -0.01 / +0.84 | -0.10 / +0.37 | +0.01 / +0.60 |
| OB zones 3m | -0.21 / +0.37 | no change | -0.48 / +0.27 | -0.22 / +0.45 |
| OB zones 1:4 | -0.16 / +0.24 | no change | -0.21 / +0.24 | -0.14 / +0.36 |

They already trade only with the 4h trend. The gains are in the last 180 days, the prices their
settings were tuned on; on older prices nothing moves by more than 0.04R for the better. Worth
watching live: "no room" and "tight stop" on MTF trend and OB bands.

## Entry filters on the alert ideas

Tags: engine/analysis/entrytags.py. "All" = with the 4h trend, near a zone and with room.

| Idea | Symbol | As is (older / 180 d) | With the 4h trend | Near a zone | All |
|---|---|---|---|---|---|
| Confluence | BTC | +0.00 / -0.18 | -0.00 / -0.25 | -0.03 / -0.14 | -0.08 / -0.23 |
| Near miss | BTC | -0.09 / -0.26 | -0.09 / -0.46 | -0.11 / -0.25 | -0.18 / -0.44 |
| Reversal | BTC | -0.00 / -0.11 | -0.07 / +0.09 | -0.05 / -0.08 | +0.06 / -0.24 |
| Retest | BTC | -0.29 / -0.18 | -0.24 / -0.06 | -0.21 / -0.10 | -0.16 / -0.20 |
| False break | BTC | -0.25 / -0.03 | -0.13 / -0.36 | -0.68 / -0.24 | -0.38 / -0.76 |
| Smart money 15m | BTC | -0.37 / -0.47 | -0.38 / -0.43 | -0.40 / -0.54 | -0.39 / -0.34 |
| Smart money 60m | BTC | -0.14 / -0.19 | -0.11 / -0.11 | -0.40 / -0.60 | -0.09 / -0.43 |
| Confluence | gold | - / -0.14 | - / -0.07 | - / -0.23 | - / -0.24 |
| Smart money 15m | gold | - / -1.05 | - / -1.23 | - / -2.59 | - / -2.67 |

- No filter gives a plus in both periods. The one "All" plus (BTC reversal, 35 older trades) loses lately.
- A held retest within 24 h of a reversal alert (idea 6, part 2): BTC -0.29 / -0.21, gold -0.27.
- MTF trend without its "far from a zone" trades: -0.16 older, +1.71 lately (17 trades): not stable.

Not tested: the pullback bot (3m EMA) and the autopilot have no replay with these tags; their live
paper trades are tagged instead.

So nothing is blocked. Every trade is tagged and compared (Bot -> Overview, Jarvis `entry_tags`); a
tag that stays clearly worse (20+ trades each side, losing, 0.3R behind) is worth a filter then.
Don't re-ask for these rules on the same prices.
