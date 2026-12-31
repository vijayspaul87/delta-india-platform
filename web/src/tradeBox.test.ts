import { describe, expect, it } from "vitest";
import { boxShape, headline, secondChance, type TradeBox } from "./tradeBox";

const box = (p: Partial<TradeBox>): TradeBox => ({
  kind: "probable", side: "buy", time: 3600, entry: 100, stop0: 90, stop: 90, target: 120, trail_from: null, ...p,
});

describe("the trade box", () => {
  it("green to the target, red to the stop, with the points", () => {
    const s = boxShape(box({}));
    expect(s.zones).toEqual([{ a: 100, b: 90, good: false }, { a: 100, b: 120, good: true }]);
    expect(s.levels.map((l) => l.text)).toEqual([
      "★ PROBABLE BUY 100", "Stop 90 · lose 10 points", "Target 120 · make 20 points",
    ]);
    expect(s.levels.map((l) => l.short)).toEqual(["BUY 100", "Stop 90 (−10)", "Target 120 (+20)"]);
  });

  it("a sell is the other way up, with the same points", () => {
    const s = boxShape(box({ side: "sell", stop: 110, stop0: 110, target: 80 }));
    expect(s.up).toBe(false);
    expect(s.levels.map((l) => l.text)).toEqual([
      "★ PROBABLE SELL 100", "Stop 110 · lose 10 points", "Target 80 · make 20 points",
    ]);
  });

  it("STRONG has no target: green to where the stop follows, no arrow of its own", () => {
    const s = boxShape(box({ kind: "strong", target: null, trail_from: 115 }));
    expect(s.zones[1]).toEqual({ a: 100, b: 115, good: true });
    expect(s.levels[2]!.text).toBe("No target · stop follows from 115");
  });

  it("a stop that moved: still a loss under the entry, kept points over it", () => {
    const under = boxShape(box({ kind: "strong", target: null, trail_from: 115, stop: 95 }));
    expect(under.zones).toEqual([{ a: 100, b: 95, good: false }]);
    const over = boxShape(box({ kind: "strong", target: null, trail_from: 115, stop: 130 }));
    expect(over.zones).toEqual([{ a: 100, b: 130, good: true }]);
    expect(over.levels[1]!.text).toBe("Stop 130 · keeps 30 points");
    expect(boxShape(box({ kind: "strong", target: null, stop: 100 })).zones).toEqual([]);
  });
});

describe("the one answer at the top", () => {
  const strong = box({ kind: "strong", entry: 48862.5, stop0: 47826.5, stop: 48042.5, target: null });
  it("the running trade, and that it is late to join (the owner's chart, 31 Dec)", () => {
    expect(headline(strong, 50783.5)).toEqual({
      call: "BUY",
      text: "⚡ STRONG from 48,862.5, running +1,921 points",
      late: "Late to start now: its stop is 2,741 points away",
    });
    expect(headline(strong, 48800)).toMatchObject({ late: null });
    expect(headline(strong, 48800).text).toContain("−62.5 points");
  });
  it("a sell counts the other way", () => {
    const h = headline(box({ side: "sell", stop: 110, stop0: 110, target: 80 }), 95);
    expect(h).toEqual({ call: "SELL", text: "★ PROBABLE from 100, running +5 points", late: "Late to start now: its stop is 15 points away" });
  });
  it("says it when the 4h trend turned against the trade", () => {
    expect(headline({ ...strong, turned: true }, 50000).turned).toBe("4h trend turned down: don't start a new BUY");
    expect(headline(strong, 50000).turned).toBeUndefined();
  });
  it("a second chance shows while it is news and its stop holds", () => {
    const b = { ...strong, again: { time: 1000, entry: 50900, stop: 49700 } };
    expect(secondChance(b, 51000, 2000)).toBe("Second chance: BUY near 50,900 · stop 49,700");
    expect(secondChance(b, 51000, 1000 + 5 * 3600)).toBeNull();
    expect(secondChance(b, 49600, 2000)).toBeNull();
    expect(secondChance({ ...b, turned: true }, 51000, 2000)).toBeNull();
    expect(secondChance(strong, 51000, 2000)).toBeNull();
  });
  it("WAIT without a trade, and never WAIT for an answer that is missing", () => {
    expect(headline(null, 1).call).toBe("WAIT");
    expect(headline(undefined, 1).call).toBeNull();
  });
});
