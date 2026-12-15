import { describe, expect, it } from "vitest";
import { TL_COLOR, autoTrendLines, buckets, findLine } from "./trendlines";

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
  it("an upper line through lower highs (LH) and a lower one through higher lows (HL)", () => {
    const lines = autoTrendLines(bars(waves(60, 20, 15)));
    const res = lines.find((l) => l.id === "auto-tl-res")!;
    const sup = lines.find((l) => l.id === "auto-tl-sup")!;
    expect(res.b!.p).toBeLessThan(res.a.p); // falling
    expect(sup.b!.p).toBeGreaterThan(sup.a.p); // rising
    expect([res.label, sup.label]).toEqual(["LH trend line", "HL trend line"]);
    expect(res.color).toBe(TL_COLOR);
    expect(res.dashed && res.ray && sup.ray).toBe(true); // on to the price axis
  });
  it("labels higher highs and lower lows too (whatever the direction)", () => {
    const up = autoTrendLines(bars(waves(60, -20, 15)));
    expect(up.find((l) => l.id === "auto-tl-res")!.label).toBe("HH trend line");
    const down = autoTrendLines(bars(waves(60, 20, -15)));
    expect(down.find((l) => l.id === "auto-tl-sup")!.label).toBe(
      "LL trend line",
    );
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
