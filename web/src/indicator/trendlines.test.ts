import { describe, expect, it } from "vitest";
import { autoTrendLines, buckets, findLine } from "./trendlines";

/** 30m candles from a list of closes; highs / lows 10 either side. */
const bars = (closes: number[], t0 = 1_800_000_000) =>
  closes.map((c, i) => ({
    time: t0 + i * 1800,
    open: c,
    high: c + 10,
    low: c - 10,
    close: c,
    volume: 1,
  }));

/** Waves: peaks every 12 candles, each `step` lower (falling highs) and troughs `lift` higher. */
function waves(n: number, step: number, lift: number): number[] {
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    const w = Math.floor(i / 12);
    const phase = Math.abs((i % 12) - 6) / 6; // 1 at troughs, 0 at peaks
    const peak = 1000 - w * step;
    const trough = 800 + w * lift;
    out.push(trough + (peak - trough) * (1 - phase));
  }
  return out;
}

describe("auto trend lines (30m swings)", () => {
  it("draws a falling resistance through two lower highs and a rising support", () => {
    const lines = autoTrendLines(bars(waves(60, 20, 15)));
    const res = lines.find((l) => l.id === "auto-tl-res")!;
    const sup = lines.find((l) => l.id === "auto-tl-sup")!;
    expect(res.b!.p).toBeLessThan(res.a.p); // falling
    expect(sup.b!.p).toBeGreaterThan(sup.a.p); // rising
    expect(res.dashed && sup.dashed).toBe(true);
    expect(res.b!.t).toBeGreaterThan(1_800_000_000 + 59 * 1800); // extends to the right
  });
  it("skips a line that a close has broken", () => {
    const c = waves(60, 20, 15);
    c[c.length - 1] = 1100; // closes far above every falling line
    const bk = buckets(bars(c));
    expect(findLine(bk, true)).toBeNull();
  });
  it("groups smaller candles into 30m and keeps the time of the high", () => {
    const small = bars([1, 5, 2, 3], 1_800_000_000).map((b, i) => ({
      ...b,
      time: 1_800_000_000 + i * 600,
    }));
    const [b0, b1] = buckets(small);
    expect(b0!.high).toBe(15);
    expect(b0!.highT).toBe(1_800_000_000 + 600);
    expect(b1!.close).toBe(3);
  });
});
