-- Missed ideas and confluence traded in PAPER, one strategy per idea type (owner's request,
-- 2026-12-16: "build faith" before ever using them for orders). The setups agent opens the
-- paper trade when an idea alert fires (entry the alert's close, its stop, a 2R target); the
-- bot closes it on 1m candles with fees; results show per type in the leaderboard and the
-- reports. Paper only: other states place nothing (engine/agents/setups/__init__.py).
INSERT INTO strategies (name, state, paused, description) VALUES
  ('confluence', 'paper', FALSE,
   'Confluence of the chart''s indicators on 30m: 4h trend (x2), 30m EMAs 20/50, structure, a '
   'location (supply / demand zone, LH / HL trend line, value-area edge, POC), a rejection '
   'candle, RSI room, inside the value area; trades at 6 of 8 or more. Entry the 30m close, '
   'stop beyond the candle / level (0.3-1.5 %), target 2R. Paper only.'),
  ('confluence_strong', 'paper', FALSE,
   'Only the STRONG confluence ideas: 8 of 8, or 7 of 8 with an OB idea or a retest on the '
   'same side within 2 h. Same entry, stop and 2R target. Paper only.'),
  ('missed_near', 'paper', FALSE,
   'Near misses: every first rejection from a 30m order block that the OB zones strategy '
   'skipped (counter-trend, weak close, value area...), 7m close entry, stop beyond the zone, '
   'target 2R. Paper only: measures whether the skipped ideas would have paid.'),
  ('missed_reversal', 'paper', FALSE,
   'Trend reversals: a 30m close above the last lower high / below the last higher low; '
   'entry the close, stop beyond the extreme since that swing, target 2R. Paper only.'),
  ('missed_retest', 'paper', FALSE,
   'Retests of missed ideas (near miss, reversal, zone break) that held: the probable BUY / '
   'SELL alerts; entry the 7m close, stop beyond the retest, target 2R. Paper only.'),
  ('missed_failed', 'paper', FALSE,
   'False breaks: a trend reversal whose broken level gave way again; with the old trend, '
   'stop beyond the level, target 2R. Paper only.')
ON CONFLICT (name) DO NOTHING;
