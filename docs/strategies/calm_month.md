# STRONG only in calm months, and small decision trees as a filter (2026-12-28)

Owner: "can we mix trees with our strategies and check if it's helpful". The trees come from the open-source
intelligent-trading-bot project; its own recipe (predict the next hours from hourly prices) showed no reliable
edge on bitcoin or gold after costs, so here they only choose among our own ideas.

Costs in every number: 0.05% fee with GST and 0.02% slippage per side, funding 0.01% per 8 h. One trade per
symbol at a time, STRONG's own exits (stop 1.5 ATR(4h), trail 5 ATR(4h) from +1R), every STRONG idea (one per
4h candle), closed hours only.

## 1. Known prices (bitcoin 2020-23 and two years to 2026, gold)
| | All ideas | Trees choose | Calm month |
|---|---|---|---|
| Confluence with room | +0.17R | +0.09R (worse) | not tested |
| STRONG | +0.20R | +0.40R | - |
| STRONG, months with enough history | +0.28R x 307 | - | +0.50R x 213 |

What the trees mostly used was how far prices had spread lately, so the simple rule was written down from that:
**calm = the standard deviation of the last 672 hourly closes, over the price, is at or below the median of the
same number over the last 365 days** (at least 90 days of it). It was made while looking at these prices, so the
last column proves nothing by itself.

## 2. Prices the rule was not made from (locked before looking)
| | All ideas | Calm month | Trees | Luck does as well |
|---|---|---|---|---|
| Bitcoin Dec 2023 - Dec 2024 | +0.13R x 75 | **+0.41R x 33** | +0.44R x 49 | 20% |
| Ether | +0.15R x 226 | **+0.41R x 140** | +0.29R x 166 | 4% |
| Solana | +0.27R x 184 | **+0.32R x 123** | +0.25R x 146 | 38% |
| All three | +0.19R x 485 | **+0.37R x 296** | +0.29R x 361 | |

The worst losing run was smaller with the rule on all three. The simple rule did as well as the trees, so there
is no model to train or trust: the app uses the rule.

## 3. Why it is not proven
- Without its best five trades each result is around zero or below: a few big winners carry it.
- Luck alone does as well in 1 of 5 (bitcoin) and more than 1 of 3 (solana) tries. The three move together.
- The window matters: 14 days did not help (+0.21R against +0.29R), 20 days about equal, 7 and 42 days did.
- Gold had too few trades to say anything.

## 4. In the app
`conviction_calm` (engine/analysis/calm.py, migration 0087), paper only, beside `conviction_4h`. It takes the ideas
from `exit_ideas` and not from the alerts: an alert is only sent when no STRONG runs on the symbol, but the study
took every idea. For the same reason it also takes ideas Claude holds back. Not part of the self-improvement
engine: its exits stay as tested. Judge it at 30 or more closed trades against `conviction_4h`; months away.
Don't tune the window or the median on the prices above.
