import { describe, expect, it } from "vitest";
import { boxShape, type TradeBox } from "./tradeBox";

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
    expect(s.run).toBeNull();
  });

  it("a sell is the other way up, with the same points", () => {
    const s = boxShape(box({ side: "sell", stop: 110, stop0: 110, target: 80 }));
    expect(s.up).toBe(false);
    expect(s.levels.map((l) => l.text)).toEqual([
      "★ PROBABLE SELL 100", "Stop 110 · lose 10 points", "Target 80 · make 20 points",
    ]);
  });

  it("STRONG has no target: green to where the stop follows, then let it run", () => {
    const s = boxShape(box({ kind: "strong", target: null, trail_from: 115 }));
    expect(s.zones[1]).toEqual({ a: 100, b: 115, good: true });
    expect(s.levels[2]!.text).toBe("No target · stop follows from 115");
    expect(s.run).toBe(115);
  });

  it("a stop that moved: still a loss under the entry, kept points over it", () => {
    const under = boxShape(box({ kind: "strong", target: null, trail_from: 115, stop: 95 }));
    expect(under.zones).toEqual([{ a: 100, b: 95, good: false }]);
    expect(under.run).toBe(100);
    const over = boxShape(box({ kind: "strong", target: null, trail_from: 115, stop: 130 }));
    expect(over.zones).toEqual([{ a: 100, b: 130, good: true }]);
    expect(over.levels[1]!.text).toBe("Stop 130 · keeps 30 points");
    expect(over.run).toBe(130);
    expect(boxShape(box({ kind: "strong", target: null, stop: 100 })).zones).toEqual([]);
  });
});
