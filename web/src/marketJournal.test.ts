import { describe, expect, it } from "vitest";
import { outcomeBadge, rateText, weakSpot, type Scorecard } from "./components/MarketJournal";

const r = (calls: number, hit: number, miss: number, rate: number | null) => ({
  calls,
  hit,
  miss,
  time: calls - hit - miss,
  hit_rate: rate,
});

describe("market journal helpers", () => {
  it("labels how a call turned out", () => {
    const at = "2026-12-18T10:00:00Z";
    expect(outcomeBadge({ outcome: "hit", at, horizon_min: 60 })).toEqual({ text: "HIT", kind: "ok" });
    expect(outcomeBadge({ outcome: "miss", at, horizon_min: 60 }).kind).toBe("critical");
    expect(outcomeBadge({ outcome: "time", at, horizon_min: 60 }).text).toBe("RAN OUT OF TIME");
    expect(outcomeBadge({ outcome: null, at, horizon_min: 60 }).text).toMatch(/^CHECKING TILL \d\d:\d\d$/);
  });
  it("says the record in plain words", () => {
    expect(rateText(r(0, 0, 0, null))).toBe("no graded calls yet");
    expect(rateText(r(1, 1, 0, 1))).toBe("100% hit rate · 1 call (1 hit, 0 missed, 0 ran out of time)");
    expect(rateText(r(20, 11, 9, 0.55))).toMatch(/^55% hit rate · 20 calls/);
  });
  it("points at the weakest group with enough calls", () => {
    const sc: Scorecard = {
      days: 14,
      ...r(12, 6, 5, 0.545),
      by_bias: { up: r(6, 4, 2, 0.667) },
      by_confidence: { high: r(2, 0, 2, 0) }, // too few calls to judge
      by_trend: { "against the 4h trend": r(5, 1, 4, 0.2), "with the 4h trend": r(7, 5, 1, 0.833) },
    };
    expect(weakSpot(sc)).toBe("Weak spot: against the 4h trend calls hit 20% of 5");
    expect(weakSpot({ ...sc, by_trend: {} })).toBeNull();
  });
});
