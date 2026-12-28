# Reversal patterns on the chart (28 Dec 2026)

The owner asked for the major trend-reversal shapes on every timeframe. They are a chart layer ("Patterns"),
information only: nothing alerts, scores or trades on them.

## What is drawn
Double top (M) and bottom (W), triple top and bottom, head and shoulders and its inverse, rising and falling wedge
(engine/analysis/chartpatterns.py). Closed candles only; a shape is complete at the close through its neckline and is
never added to the past later. Only major ones: turning points with a move of 3 ATR back from each, the shape at least
3 ATR high within 150 candles, after a move of at least 1.5 times its height. "Forming" needs price 1 ATR back from the
last top or bottom. Wrong: beyond that top or bottom by 0.2 ATR. Target: the shape's height from the neckline.

## Do they earn?
Every shape the detector finds, entered at the close that completes it, against 6 entries each at random times with the
same side, stop and target distance. After fees (0.128% both ways). BTC April 2020 to December 2026 (1m and 3m: last two
years), gold April 2025 to December 2026. R a trade:

| Timeframe | BTC shapes | BTC random | n | Gold shapes | Gold random | n |
|---|---|---|---|---|---|---|
| 5m | -0.33 | -0.27 | 3622 | -1.37 | -1.36 | 930 |
| 15m | -0.17 | -0.12 | 1024 | -0.95 | -0.60 | 285 |
| 30m | -0.14 | -0.08 | 503 | -0.43 | -0.24 | 112 |
| 1h | -0.14 | -0.08 | 231 | -0.09 | -0.17 | 46 |
| 2h | -0.10 | -0.04 | 107 | +0.04 | -0.21 | 29 |
| 4h | -0.19 | +0.05 | 66 | -0.35 | -0.18 | 17 |

No better than random. The best with a fair count, BTC double top on 1h (63% reached the target, +0.06R on 63) and 2h
(+0.08R on 33), are well inside luck, and picked from many. Head and shoulders was the worst: it reached its target in
about a quarter of cases. An earlier test with other rules (26 Dec) said the same.

The chart shows each shape's own past record beside its name, from engine/analysis/chart_patterns.json (rounded results
of this test; not refreshed by the app). The detector's limits were loosened once after the first run, because it missed
plain shapes with small wiggles inside, not to improve a result; both runs lost.
