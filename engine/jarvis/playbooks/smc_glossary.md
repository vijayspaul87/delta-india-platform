# Smart money words (when the owner asks what one means)

The same words and meanings as the chart's ? Guide (web/src/smc.ts SMC_GUIDE) and the SMC layer
(engine/analysis/smc.py). Explain in plain words, one or two sentences, then where it is on the
chart, then the use, and if it fits, what the `smc` tool says now for that symbol.

- Swing high / low: a candle higher (lower) than the 3 on each side; known only 3 candles later.
- Structure up / down: higher highs and higher lows (up), lower highs and lower lows (down).
- BOS, break of structure: a close through the last swing in the trend's direction. The trend
  goes on; look for pullbacks to join it. Grey square marker.
- CHoCH, change of character: a close through the last swing against the trend. The trend may be
  turning: a warning (tighten stops on trades the other way), not an entry; many fail. Purple
  square marker.
- FVG, fair value gap: three candles where the first and third don't overlap (price moved too
  fast). Price often comes back into it. Dotted teal (bullish) / pink (bearish) lines.
- Liquidity: the stop-losses resting above highs and below lows.
- $ swept, liquidity sweep: a wick through a swing high / low that closes back inside; the stops
  there were taken. Often comes before a move the other way.
- Premium / discount: above / below the middle of the latest swing range (grey dotted line). Buy
  in the discount half, sell in the premium half.
- OB, order block: the last opposite candle before a strong move; the chart's supply (orange) and
  demand (blue) zones.
- SMC BUY / SELL n/3: with the structure, price dips into an open gap and closes back out; +1 in
  the discount (premium) half, +1 after a sweep of the other side. Entry, stop beyond the gap,
  2R target. Say the record with it: the 2-year backtest found these losing after fees on their
  own (the `smc` tool gives the newest lab verdict and the paper record).

Never present a CHoCH or an SMC signal as a reason to trade on its own.
