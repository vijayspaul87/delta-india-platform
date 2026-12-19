import { describe, expect, it } from "vitest";
import {
  JV_RES_COLOR,
  JV_SUP_COLOR,
  MINOR_COLOR,
  TL_COLOR,
  autoTrendLines,
  jarvisLinesNote,
  jarvisTrendLines,
  shortLine,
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

/** 7m candles from closes (highs / lows 2 either side). */
const small = (closes: number[]) =>
  closes.map((c, i) => ({ time: 1_800_000_000 + i * 420, open: c, high: c + 2, low: c - 2, close: c, volume: 1 }));
/** Zig-zag through the given turning points, `n` candles per leg. */
function zig(points: number[], n = 6): number[] {
  const out: number[] = [];
  for (let k = 0; k + 1 < points.length; k++)
    for (let s = 0; s < n; s++) out.push(points[k]! + ((points[k + 1]! - points[k]!) * s) / n);
  out.push(points[points.length - 1]!);
  return out;
}

describe("Jarvis's own trend lines (\"plot trendlines\")", () => {
  it("outer swing lines plus short lines through the latest LH / HL, all kept as drawings", () => {
    const lines = jarvisTrendLines(bars(waves(60, 20, 15)), 30, "k1");
    const ids = lines.map((l) => l.id);
    expect(ids.slice(0, 2)).toEqual(["jv-tl-k1-res", "jv-tl-k1-sup"]);
    const res = lines[0]!;
    const sup = lines[1]!;
    expect(res.color).toBe(JV_RES_COLOR);
    expect(sup.color).toBe(JV_SUP_COLOR);
    expect(res.dashed).toBe(false);
    expect(res.ray).toBe(true);
    expect(res.label).toBe("Jarvis LH 30m");
    expect(lines.some((l) => l.id.startsWith("auto-"))).toBe(false); // editable, not automatic
    for (const l of lines.slice(2)) {
      expect(l.id).toMatch(/^jv-tl-k1-short-(res|sup)$/);
      expect(l.dashed).toBe(true);
    }
  });
  it("short HL line in an up move; a close under it marks it broken (turn down)", () => {
    // higher lows 100 -> 110 -> 120, then a drop through the line
    const up = small(zig([130, 100, 140, 110, 150, 120, 160, 140, 155]));
    const ok = shortLine(up.slice(0, 40), false)!;
    expect(ok.broken).toBe(false);
    expect(up[ok.j]!.low).toBeGreaterThan(up[ok.i]!.low); // a higher low
    const down = small(zig([130, 100, 140, 110, 150, 120, 160, 100]));
    const br = shortLine(down, false)!;
    expect(br.broken).toBe(true);
    const lines = jarvisTrendLines(down, 7, "k3");
    const sh = lines.find((l) => l.id.endsWith("short-sup"))!;
    expect(sh.label).toBe("Jarvis short HL 7m · broken ↓");
    expect(jarvisLinesNote(lines, "7m")).toContain("possible turn down");
  });
  it("short LH line in a down move, broken upward by a rally (turn up)", () => {
    const dn = small(zig([100, 160, 120, 150, 110, 140, 100, 170]));
    const l = shortLine(dn, true)!;
    expect(dn[l.j]!.high).toBeLessThan(dn[l.i]!.high); // a lower high
    expect(l.broken).toBe(true);
    expect(jarvisLinesNote(jarvisTrendLines(dn, 7, "k4"), "7m")).toContain("possible turn up");
  });
  it("nothing to draw on too few candles", () => {
    expect(jarvisTrendLines(bars([100, 101]), 7, "k2")).toEqual([]);
  });
});
