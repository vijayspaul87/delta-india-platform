import { describe, expect, it } from "vitest";
import { computeProfile, liveSwing, type OHLCV } from "./frvp";

const bar = (
  time: number,
  lo: number,
  hi: number,
  vol: number,
  up = true,
): OHLCV => ({
  time,
  open: up ? lo : hi,
  close: up ? hi : lo,
  high: hi,
  low: lo,
  volume: vol,
});

describe("FRVP", () => {
  // heavy trading at 100-110 and 140-150, a fast move through 110-140 (thin)
  const bars = [
    ...Array.from({ length: 20 }, (_, i) =>
      bar(i * 60, 100, 110, 100, i % 2 === 0),
    ),
    bar(20 * 60, 110, 140, 5),
    ...Array.from({ length: 20 }, (_, i) =>
      bar((21 + i) * 60, 140, 150, 60, false),
    ),
  ];
  it("gap boxes: widened over the thin area, a lower one too, 3 thin rows at least", () => {
    // volume by price row (70 rows from 0 to 70): heavy, a thin dip with light shoulders,
    // heavy, then a second thin run near the bottom; one thicker row inside is bridged
    const vol = (r: number) =>
      r >= 40 && r < 46
        ? 1
        : r === 39 || r === 46
          ? 6
          : r >= 10 && r < 14
            ? r === 12
              ? 8
              : 1
            : 20;
    const bars: OHLCV[] = [];
    for (let r = 0; r < 70; r++)
      bars.push({
        time: 1000 + r,
        open: r + 0.5,
        high: r + 0.99,
        low: r + 0.01,
        close: r + 0.5,
        volume: vol(r),
      });
    const p = computeProfile(bars, 1000, 1069)!;
    const g = [...p.gaps].sort((a, b) => b.lo - a.lo);
    expect(g).toHaveLength(2);
    expect(g[0]!.lo).toBeLessThanOrEqual(39.1); // widened over the light shoulder rows
    expect(g[0]!.hi).toBeGreaterThanOrEqual(46.9);
    expect(g[1]!.lo).toBeLessThanOrEqual(10.1); // the lower thin area, one box
    expect(g[1]!.hi).toBeGreaterThanOrEqual(13.9);
  });
  it("finds the POC, the value area and the low-volume gap", () => {
    const p = computeProfile(bars, 0, 41 * 60, 50)!;
    expect(p.byVolume).toBe(true);
    expect(p.poc).toBeGreaterThanOrEqual(100);
    expect(p.poc).toBeLessThanOrEqual(110);
    expect(p.val).toBeGreaterThanOrEqual(100);
    expect(p.vah).toBeLessThanOrEqual(150.01);
    expect(p.gaps.length).toBeGreaterThan(0);
    const g = p.gaps[0]!;
    expect(g.lo).toBeGreaterThanOrEqual(109);
    expect(g.hi).toBeLessThanOrEqual(141);
    expect(p.rows.reduce((s, r) => s + r.up + r.down, 0)).toBeCloseTo(
      20 * 100 + 5 + 20 * 60,
    );
    expect(p.rows.some((r) => r.down > 0 && r.up === 0)).toBe(true); // falling candles split out
  });
  it("only the chosen range; too few candles: none; no volume: a time profile", () => {
    expect(computeProfile(bars, 21 * 60, 40 * 60)!.bottom).toBe(140);
    expect(computeProfile(bars, 0, 60)).toBeNull();
    const tpo = computeProfile(
      bars.map((b) => ({ ...b, volume: 0 })),
      0,
      41 * 60,
    )!;
    expect(tpo.byVolume).toBe(false);
  });
});

describe("live FRVP: yesterday's high to today's low", () => {
  const D = 1_797_206_400; // 2026-12-14 00:00 UTC = "today" below
  const b = (time: number, low: number, high: number) => ({
    time,
    open: low,
    high,
    low,
    close: high,
    volume: 1,
  });
  it("anchors on yesterday's high and follows today's new lows", () => {
    const bars = [
      b(D - 50000, 100, 140),
      b(D - 20000, 90, 120),
      b(D + 1800, 85, 100),
      b(D + 3600, 70, 90),
    ];
    expect(liveSwing(bars)).toEqual({
      from: D - 50000,
      to: D + 3600,
      high: 140,
      low: 70,
    });
    const newLow = [...bars, b(D + 7200, 60, 75)];
    expect(liveSwing(newLow)!.to).toBe(D + 7200); // moved to the new low
    expect(liveSwing(bars.slice(2))).toBeNull(); // no candles of yesterday loaded
  });
});
