# OB zones, 7m entries (`ob_zones_7m`, 2026-12-13)

Order-block zones from the **30m** chart, entries timed on **7m** candles, in the **4h** trend.
For trading from a 7m chart; on BTC alone `trend_zones.md` (all on 30m) tested stronger.

## 3m or 7m entries (2026-12-30)
Entries were on 3m from 2026-12-15 and are on 7m again: the owner's choice, one timeframe everywhere.
R a trade after fees, GST and slippage (funding left out), same rules otherwise:

| Prices | 3m | 7m |
|---|---|---|
| bitcoin, June 2020 to November 2023 | +0.26 (250 trades, t 0.9) | +0.00 (233, t 0.0) |
| bitcoin, the last 2 years | -0.04 (132) | -0.21 (133, t -1.0) |
| gold, since April 2026 | +0.28 (33) | +0.38 (28) |

None of these is proven either way, but 7m was weaker on bitcoin in both periods.

## Rules (defaults; editable on the Strategies page)
- **Trend:** 4h EMA 50 > EMA 200 and 4h close > EMA 200 → longs only; mirrored → shorts only.
- **Zones:** the newest unbroken order block on 30m candles (the owner's indicator logic,
  look-back 14), each traded once, ignored after 300 30m bars. An entry bar sees only 30m bars
  that have closed by its own close.
- **Entry:** a 7m candle in the trend direction dips into the zone and closes back out, in the
  top 40 % of its range (long) / bottom 40 % (short). Limit order at the close, 3 bars.
- **Stop:** beyond the zone + 0.25 x the **30m** ATR; at least 0.5 ATR and 0.6 % of price.
- **Exit:** trailing stop 10 x the **30m** ATR after +1R; out when the 4h trend turns
  (was 8 until 2026-12-15, see "Trailing stop" below).

Settings behind it (any OB strategy can use them): Zones from timeframe, Stops and trail sized
by the zone timeframe's ATR, Strong rejection close.

## Example trade
![A real OB zones short from the backtest](ob_zones_example.png)

A short in the 4h down-trend: a 3m candle pokes into the 30m supply zone (64,450-64,932) and
closes back below it near its low; sell limit at the close 64,231, stop above the zone 65,075
(1R = 843 points); no target; the stop trails 10 x the 30m ATR once +1R; out at 60,474: +4.39R.

## How it was found (180 days of testnet mark price, fees and slippage in)
| BTC + ETH, avg R per trade | |
|---|---|
| order blocks on the 7m chart | about -0.1R |
| 30m zones, 7m entries, 7m ATR | +0.14R BTC / -0.10R ETH |
| + stops and trail by the 30m ATR | +0.73R / +0.10R |
| + strong rejection close, trail 8 | **+0.82R (45 trades, PF 2.14) / +0.35R (42, PF 1.53)** |

Kept only what improved both coins. Rejected: first touch only, 4h EMA slope, 1h trend
agreement and no weekend entries (helped BTC, hurt ETH), deeper zone tap, 4h zone confluence
(too few trades), active-market filter, half profit at 2R (cuts the winners), wider stop
buffer (no effect).

**Read before trading it:** BTC+ETH together 87 trades, +0.59R, max drawdown 15R, longest
losing run 13. By month: Jul -1.3R, **Aug +40.2R**, Sep +13.6R, Oct -10.7R, Nov +13.1R, Dec
-3.2R; the last ~60 days were about flat (BTC +0.06R, ETH +0.20R). A trend strategy: it earns
in trending months. Paper first, at most 0.5 % risk per trade live.

Reproduce: `uv run python -m engine.scripts.backtest_mtf --json candles_1m.json --ltf 7 --htf 240
--params '{"trend_source":"htf","htf_mode":"ema","setups":["ob_retest"],"zone_minutes":30,"zone_atr":true,"strong_close":true,"trail_atr":10}'`

## Trailing stop (2026-12-15, BTC only, 180 days, fees in)
Exits compared on the same entries. R per trade, all 180 days / last 60 days:

| Exit | Trades | Win | R / trade | PF | Max DD | Last 60 d |
|---|---|---|---|---|---|---|
| Fixed target 1.5R / 2R / 3R | 43-50 | 26-54 % | -0.02 to -0.10 | under 1 | 8-11 % | negative |
| Trail 6 ATR after 1R | 48 | 40 % | +0.92 | 2.45 | 6.2 % | +0.06 |
| Trail 8 ATR after 1R (old default) | 45 | 31 % | +0.82 | 2.14 | 7.7 % | +0.06 |
| **Trail 10 ATR after 1R (new default)** | **41** | **24 %** | **+1.13** | **2.48** | **7.7 %** | **+0.95** |
| Trail 10 ATR + break-even at 1R | 47 | 53 % | +0.88 | 2.67 | 6.0 % | +0.67 |
| Trail 12 ATR after 1R | 39 | 18 % | +1.05 | 2.24 | 7.6 % | +0.55 |

- Fixed targets lose: this strategy's profit comes from a few long trends, so the trail is the
  edge. Starting the trail at 0.5R, 1R, 1.5R or 2R changes little.
- 10 ATR earned the most and held up in the last 60 days. Break-even at 1R gives back about
  0.25R per trade for twice the win rate, a smaller drawdown and a steadier curve: choose it
  (Stop to break-even after = 1) if losing runs are hard to sit through.
- Only about 40 trades: the gap between 8, 10 and 12 is partly luck. Check it on paper
  (Bot -> Analysis) before trusting it.

## Run it
Bot page (or Strategies) → **OB zones, 7m entries** → Paper → Start. It needs about 33 days of
1m candles (see `trend_zones.md`, backfill). On a live server Paper is simulated in the bot
ledger, so it can run next to Trend zones on BTCUSD; two strategies sending real orders on one
symbol are still refused.
