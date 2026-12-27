import { describe, expect, it } from "vitest";
import { headline, kindName, state, type LearnedKind, type Learning } from "./alertLearning";

const g = (o: Partial<LearnedKind> = {}): LearnedKind => ({
  kind: "signal.frvp", symbol: "BTCUSD", right: 4, failed: 6, missed: 1, saved: 1, trades: 9,
  avg_r: -0.2, verdict: "early", doubted: null, ...o,
});
const b = (kinds: LearnedKind[]): Learning => ({ days: 90, min_trades: 20, kinds, lessons: [], last: null });

describe("alert learning", () => {
  it("sums up every kind", () => {
    expect(headline(b([g(), g({ symbol: "XAUTUSD", right: 1, failed: 0 })]))).toBe(
      "5 of 11 BUY and SELL alerts were right in the last 90 days. WAIT avoided 2 losses and missed 2 winners.",
    );
    expect(headline(b([]))).toContain("No finished BUY or SELL alerts");
  });
  it("a doubted kind says WAIT whatever its verdict", () => {
    expect(state(g({ verdict: "earning", doubted: "lost" }))).toEqual(["critical", "says WAIT"]);
    expect(state(g())[1]).toBe("too early");
  });
  it("names the kinds", () => {
    expect(kindName("signal.strong")).toBe("STRONG");
    expect(kindName("signal.new")).toBe("new");
  });
});
