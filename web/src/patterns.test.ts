import { describe, expect, it } from "vitest";
import { patternDrawings, patternLines, patternMarkers, patternNote, pickPatterns, type Pattern } from "./patterns";

const pat = (p: Partial<Pattern>): Pattern => ({
  kind: "double_top", name: "Double top (M)", side: "sell", status: "running", time: 1000, entry: 97,
  level: 98, stop: 111, target: 85,
  points: [{ t: 100, p: 90 }, { t: 200, p: 110 }, { t: 400, p: 98 }, { t: 600, p: 110 }],
  neck: [{ t: 200, p: 98 }, { t: 1000, p: 98 }], wedge: false, end_time: null,
  record: { n: 63, hit: 63, r: 0.06, chance: -0.07 }, ...p,
});

describe("reversal patterns on the chart", () => {
  it("draws the M through its points to the break, and the dashed neckline", () => {
    const d = patternDrawings([pat({})]);
    expect(d.map((x) => [x.a.t, x.b!.t, x.dashed])).toEqual([
      [100, 200, false], [200, 400, false], [400, 600, false], [600, 1000, false], [200, 1000, true],
    ]);
    expect(d.every((x) => x.id.startsWith("auto-pat-"))).toBe(true);
    // forming: the last leg is not there yet, so it is dashed to the neckline
    const f = patternDrawings([pat({ status: "forming", entry: null })]);
    expect(f[3]).toMatchObject({ b: { t: 1000, p: 98 }, dashed: true });
  });

  it("draws a wedge as its two lines", () => {
    const d = patternDrawings([pat({
      kind: "rising_wedge", wedge: true,
      points: [{ t: 100, p: 110 }, { t: 200, p: 95 }, { t: 300, p: 118 }, { t: 400, p: 107 }],
      neck: [{ t: 200, p: 95 }, { t: 600, p: 116 }],
    })]);
    expect(d.map((x) => [x.a.t, x.b!.t])).toEqual([[200, 600], [100, 300]]);
  });

  it("says what it is, how it went, and how often it worked before", () => {
    const text = (p: Partial<Pattern>) => patternMarkers([pat(p)])[0]!.text;
    expect(text({})).toBe("↓ M DOUBLE TOP (before: +0.06R avg)");
    expect(text({ record: null })).toBe("↓ M DOUBLE TOP (too few before)");
    expect(text({ status: "forming" })).toBe("↓ M DOUBLE TOP forming?");
    // a forming one is named at its first top, not at the crowded right edge
    expect(patternMarkers([pat({ status: "forming" })])[0]).toMatchObject({ time: 200, position: "aboveBar" });
    expect(patternMarkers([pat({})])[0]).toMatchObject({ time: 1000, position: "belowBar" });
    expect(text({ status: "target" })).toBe("↓ M DOUBLE TOP ✓ target");
    expect(text({ status: "stop" })).toBe("↓ M DOUBLE TOP ✗ failed");
    expect(patternMarkers([pat({ side: "buy", kind: "double_bottom" })])[0]).toMatchObject({ position: "aboveBar" });
  });

  it("lines only for one without a result: the level it needs, then target and where it is wrong", () => {
    expect(patternLines([pat({ status: "stop" })])).toEqual([]);
    expect(patternLines([pat({})]).map((l) => [l.price, l.title])).toEqual([[85, "pattern target"], [111, "pattern wrong"]]);
    expect(patternLines([pat({}), pat({ status: "forming" })]).map((l) => l.title)).toEqual(["needs a close below 98"]);
  });

  it("says the newest one in words, or that there is none", () => {
    expect(patternNote([], "7m")).toEqual({ text: "Patterns 7m: none lately", time: null });
    const n = patternNote([pat({ time: 2000, status: "target" }), pat({})], "7m");
    expect(n.time).toBe(2000);
    expect(n.text).toMatch(/^7m: ↓ Double top \(M\): reached its target, done · 1 Jan/);
  });

  it("keeps the newest three that do not lie over each other", () => {
    const at = (from: number, to: number) => pat({ time: to, points: [{ t: from, p: 1 }, { t: to - 1, p: 2 }] });
    const got = pickPatterns([at(0, 50), at(60, 90), at(100, 200), at(150, 300), at(310, 400)]);
    expect(got.map((p) => p.time)).toEqual([90, 300, 400]);
  });
});
