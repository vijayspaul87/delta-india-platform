import { describe, expect, it } from "vitest";
import { bounceSwing, computeProfile, liveSwing, type OHLCV } from "./frvp";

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
  it("the bounce box: today's low to now, once price is 0.75 % up from it", () => {
    const base = [
      b(D - 20000, 100, 140),
      b(D + 1800, 85, 100),
      b(D + 3600, 70, 70.2),
    ];
    const up = (k: number, hi: number) => b(D + 3600 + k * 1800, 70.1, hi);
    expect(
      bounceSwing([...base, up(1, 70.3), up(2, 70.3), up(3, 70.4)]),
    ).toBeNull(); // no move
    expect(bounceSwing([...base, up(1, 80)])).toBeNull(); // too soon
    expect(bounceSwing([...base, up(1, 70.3), up(2, 76), up(3, 75)])).toEqual({
      from: D + 3600,
      to: D + 3600 + 3 * 1800,
      high: 76,
      low: 70,
    });
  });
});
