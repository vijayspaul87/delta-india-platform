import { describe, expect, it } from "vitest";
import { computeProfile, prevDaySwing, type OHLCV } from "./frvp";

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

describe("previous day swing for FRVP", () => {
  const D = 1_797_206_400; // 2026-12-14 00:00 UTC
  const b = (time: number, low: number, high: number) => ({
    time,
    open: low,
    high,
    low,
    close: high,
    volume: 1,
  });
  it("finds the previous UTC day's high and low candles, earliest first", () => {
    const bars = [
      b(D - 86400 - 1800, 0, 999), // the day before that: ignored
      b(D - 86400, 100, 110),
      b(D - 60000, 95, 130), // the high
      b(D - 30000, 80, 100), // the low
      b(D - 1800, 90, 105),
      b(D, 50, 200), // the chosen day itself: ignored
    ];
    expect(prevDaySwing(bars, D)).toEqual({
      from: D - 60000,
      to: D - 30000,
      high: 130,
      low: 80,
    });
    expect(prevDaySwing(bars.slice(0, 1), D)).toBeNull();
  });
});
