import { describe, expect, it } from "vitest";
import {
  JV_RES_COLOR,
  JV_SUP_COLOR,
  MINOR_COLOR,
  TL_COLOR,
  autoTrendLines,
  jarvisTrendLines,
  buckets,
  findLine,
} from "./trendlines";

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
  it("an up trend: a rising HL line under the lows; no upper line while the top is new", () => {
    const up = waves(55, -20, 15); // rising peaks: the newest one is the top, 1 candle old
    const lines = autoTrendLines(bars(up));
    expect(lines.map((l) => l.id)).toEqual(["auto-tl-sup"]);
    expect(lines[0]!.label).toBe("HL trend line");
  });
  it("no candle above the upper line (or under the lower one), also after a breakout", () => {
    const c = waves(60, 20, 15);
    c[57] = 960; // a breakout above the falling line
    const bk = buckets(bars(c));
    const [a, j] = findLine(bk, true)!;
    const slope = (bk[j]!.high - bk[a]!.high) / (j - a);
    for (let m = a + 6; m < bk.length; m++)
      expect(bk[m]!.high).toBeLessThanOrEqual(
        bk[a]!.high + slope * (m - a) + 1e-9,
      );
    expect(j).toBe(57); // re-anchored on the breakout candle
  });
  it("minor lines on a lower timeframe: the chart's own candles, lighter, labelled", () => {
    const c = waves(60, 20, 15).map((p, i) => ({
      time: 1_800_000_000 + i * 300, // 5m candles
      open: p,
      high: p + 10,
      low: p - 10,
      close: p,
      volume: 1,
    }));
    const minor = autoTrendLines(c, 5);
    expect(minor.map((l) => [l.id, l.label, l.color])).toEqual([
      ["auto-tl-minor-res", "LH 5m", MINOR_COLOR],
      ["auto-tl-minor-sup", "HL 5m", MINOR_COLOR],
    ]);
    expect(autoTrendLines(c)[0]!.id).toBe("auto-tl-res"); // without minutes: major
    // above 30m: its own lines, blue, the timeframe in the label
    const h4 = autoTrendLines(
      bars(waves(60, 20, 15)).map((x, i) => ({
        ...x,
        time: 1_800_000_000 + i * 14400,
      })),
      240,
    );
    expect(h4.map((l) => [l.id, l.label, l.color])).toEqual([
      ["auto-tl-res", "LH 4h", TL_COLOR],
      ["auto-tl-sup", "HL 4h", TL_COLOR],
    ]);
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

describe("Jarvis's own trend lines (\"plot trendlines\")", () => {
  it("the swing lines on the chart's candles, as solid drawings to keep, labelled Jarvis", () => {
    const lines = jarvisTrendLines(bars(waves(60, 20, 15)), 30, "k1");
    expect(lines.map((l) => l.id)).toEqual(["jv-tl-k1-res", "jv-tl-k1-sup"]);
    const [res, sup] = lines as [(typeof lines)[0], (typeof lines)[0]];
    expect(res.color).toBe(JV_RES_COLOR);
    expect(sup.color).toBe(JV_SUP_COLOR);
    expect(res.dashed).toBe(false);
    expect(res.ray).toBe(true);
    expect(res.label).toBe("Jarvis LH 30m");
    expect(res.b!.p).toBeLessThan(res.a.p);
    expect(sup.b!.p).toBeGreaterThan(sup.a.p);
    expect(lines.some((l) => l.id.startsWith("auto-"))).toBe(false); // editable, not automatic
  });
  it("nothing to draw on too few candles", () => {
    expect(jarvisTrendLines(bars([100, 101]), 7, "k2")).toEqual([]);
  });
});
