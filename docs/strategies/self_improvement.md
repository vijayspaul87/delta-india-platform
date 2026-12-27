# The self-improvement engine (2026-12-27)

Owner: a self-improving Jarvis behind a switch; cut losses, drag the profits, don't be greedy, stick to
the plan, react to the market. Built paper only, off by default (`engine/analysis/evolve.py`; its fixed
rules in `evolve_rules.py`; switch on the Weekly review page).

It works on the two paper bots whose exits nothing else tunes: Confluence with room and the STRONG
alerts. OB zones and OB bands keep the nightly paper tuner.

## What it may try
One step on one exit setting at a time: how far the stop trails (0.5x to 2x), when it starts (0.5R to
2R), stop to the entry (off, 1R, 1.5R), leaving when the 4h trend turns (off, on), the first stop (0.75x
to 1.5x, sized to the same dollars at risk). Never a size, a target, a side, or a trade more.

## How a change is judged
Every new paper trade is replayed on the same prices with the old and the new exits. After 20 new
trades: kept when it gains at least 0.05R a trade and is about 95 % sure (t >= 1.64), dropped when it
gains nothing, else decided at 40. A kept change that does worse on its next 20 trades goes back.

## Checked before it was built
Walked over the past signals (after fees and slippage), exactly these rules:

| | Trades | Fixed exits | With the engine |
|---|---|---|---|
| Confluence with room, BTC 2020-23 | 148 | +0.23R | +0.23R |
| Confluence with room, BTC + gold, last 2 years | 93 | +0.14R | +0.11R |
| STRONG 4h, BTC 2020-23 | 194 | +0.20R | +0.23R |
| STRONG 4h, BTC + gold, last 2 years | 130 | +0.34R | +0.33R |

- **Pure luck** (no version truly better, 300 runs): 7 to 9 % of the tests were kept by luck, half of
  those went back by themselves, and the result changed by 0.00R. It does no harm.
- **A real improvement** of 0.3R a trade: found in 86 to 99 % of the runs, worth +0.16 to +0.25R.
- **The real history had none that lasted**: which exits were best changed from period to period. The
  nearest: letting STRONG winners run further (trail 2x) gained +0.67R on 2020-23 and +0.21R on BTC
  since, but -0.02R on gold.

So expect little from it soon: each bot trades about once a week per symbol, so one test takes about
10 weeks at best and up to 6 months. It is there to find an improvement if the market offers one, without being fooled.

## Can it be faster? (2026-12-27, not built)
Owner: weeks of waiting is a pain, make it more aggressive. Tested on the same past signals, each on both
bots and both periods. "Worse" = the real result fell against fixed exits.

| Faster version | Decides after | Real results |
|---|---|---|
| All changes tested at once, same bar (20 / 40 trades, 95 %) | from ~10 weeks | 3 of 4 worse |
| All at once, lower bar (5 to 20 trades, 80 to 95 %) | 3 to 10 weeks | 16 of 16 worse; STRONG +0.34R to -0.23R at the loosest |
| Every idea counted, not only the trades taken (evidence per week) | 3 to 12 weeks | 11 of 12 worse |
| Up to 2 years of past ideas as the proof | the first day | 10 of 12 worse, 1 better, 1 the same |

Each of these found a planted +0.3R improvement sooner, and none was hurt by pure luck on average. The
real market is the problem: the best exit of the last weeks was often the wrong one for the next, and most
fast changes made the trail closer (winners cut). Single results are within noise; the direction is
not encouraging. Don't loosen `evolve_rules.py` on this evidence.

Instead the owner got the **exit scoreboard** (Weekly review page, `engine/analysis/scoreboard.py`): every
idea with each version side by side from the first week, measured only.
