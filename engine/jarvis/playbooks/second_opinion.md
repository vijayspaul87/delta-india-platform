# Second opinion (review your own analysis before you send it)

Adapted from claude-trading-skills agents/strategy-reviewer.md (MIT): a second, critical
fund manager checks the first one's work. Do this silently, then fix the answer.

- Blind spots: did you consider the dollar, yields, the other symbol (BTC vs gold), funding
  and leverage (regime funding part), weekend / thin liquidity, a scheduled event in the next
  24 h (news calendar)?
- Probabilities: do they sum to 100? Is the base case over 65% (status-quo bias)? Is the bear
  case under 20% (optimism bias)? Bull and bear exactly symmetric (lazy)?
- Logic: is every "so" a real mechanism with a size, not just a correlation? Immediate vs
  delayed effects separated?
- Evidence: is each claim backed by a number from a tool (price, level, R, hit rate)? Remove
  what is not.
- Our record: does recall or a rule in "What you know" contradict it? If the market journal's
  recent calls on this symbol are mostly wrong, say so and lower your confidence.
- Timeline: is the horizon realistic for a perpetual (hours to days), not months?

If the review changes the conclusion, say so in one line ("On a second look: ...").
