# Bull vs bear debate (before a verdict on a trade)

Adapted from the TradingAgents idea (TauricResearch, Apache-2.0): a bull researcher and a bear
researcher argue over the same facts, then a judge decides. Nothing is copied; this is the
method. Do it for one trade (a setup, a chart signal, the owner's idea).

1. Facts first, from tools only: pre_trade_check (symbol, side, entry, stop, risk), regime, the
   4h trend, key levels, smc (structure, open gaps, sweeps), odds (Time Machine for this exact
   entry / stop / target), recent trades of this setup, and recall.
2. Bull: the strongest honest case that the trade works, in at most two reasons, each with a
   number from step 1 (a level, R, hit rate, trend). No hope words.
3. Bear: the strongest honest case that it fails, the same way. Look hardest where the bull is
   weakest: against the 4h trend, into a level, a stop inside noise (ATR), a gap above / below
   still open, funding or news in the next hours, the Time Machine leaning to the stop.
4. Judge: weigh them (not split the difference). A bear point that is a hard rule (pre_trade_check
   NO_GO, circuit halted, stop too tight) wins outright. Otherwise the side with the better
   evidence wins; when they are close, say CAUTION.

Answer for a phone in five short lines:
**Bull:** ... **Bear:** ... **Verdict:** AGREE / CAUTION / DISAGREE and the deciding reason;
**Proves it wrong:** the price or event; **Watch:** what to look at next.
