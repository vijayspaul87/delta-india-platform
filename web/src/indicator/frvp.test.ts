import { describe, expect, it } from "vitest";
import {
  computeProfile,
  swingChain,
  swingLeg,
  swingPivots,
  type OHLCV,
} from "./frvp";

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
  it("the last big swing: highest high to lowest low of 3 days, in their order", () => {
    // 30m candles: up to 140, down to 70 (the big leg), a bounce to 100 (43 %: a pullback)
    const path = [100, 120, 140, 120, 100, 85, 70, 85, 100, 95];
    const bars = path.map((p, i) => b(D + i * 1800, p - 1, p + 1));
    expect(swingLeg(bars.slice(0, 9))).toBeNull(); // under 10 candles
    const more = [
      ...bars,
      ...[96, 97, 98].map((p, i) => b(D + (10 + i) * 1800, p - 1, p + 1)),
    ];
    expect(swingLeg(more)).toEqual({
      from: D + 2 * 1800,
      to: D + 6 * 1800,
      high: 141,
      low: 69,
      dir: "down",
    });
    // a new low extends the leg live
    const lower = [...more, b(D + 13 * 1800, 60, 66)];
    expect(swingLeg(lower)!.to).toBe(D + 13 * 1800);
    // back 61.8 % or more from the low: a reversal, the new leg runs up from the low
    const rev = [...more, b(D + 13 * 1800, 110, 116)];
    expect(swingLeg(rev)).toEqual({
      from: D + 6 * 1800,
      to: D + 13 * 1800,
      high: 116,
      low: 69,
      dir: "up",
    });
  });
});

describe("swing chain (an FRVP from every swing broken)", () => {
  // 30m candles tracing closes through the given prices, one leg after another
  const path = (pts: number[], step = 1800, per = 8): OHLCV[] => {
    const out: OHLCV[] = [];
    let t = 1_700_000_000;
    for (let k = 0; k + 1 < pts.length; k++) {
      for (let j = 0; j < per; j++) {
        const p = pts[k]! + ((pts[k + 1]! - pts[k]!) * (j + 1)) / per;
        out.push({ time: (t += step), open: p, close: p, high: p + 0.2, low: p - 0.2, volume: 1 });
      }
    }
    return out;
  };

  it("finds the swings the market turned at, ignoring small wiggles", () => {
    // up to 120, down to 90, a small bounce to 95, down to 80, up to 110
    const bars = path([100, 120, 90, 95, 80, 110]);
    const pv = swingPivots(bars, 10);
    expect(pv.map((p) => [p.kind, Math.round(p.price)])).toEqual([
      ["low", 102], // the first candle (path starts one step above 100)
      ["high", 120],
      ["low", 80],
    ]);
  });

  it("a pullback under 61.8 % of a big leg is not a turn", () => {
    // 100 -> 200 (leg 100), back to 150 (50 %): the leg up still runs
    const pv = swingPivots(path([100, 200, 150]), 10);
    expect(pv.map((p) => p.kind)).toEqual(["low"]);
  });

  it("each swing before the last big swing gets its own FRVP, newest kept", () => {
    // spread over days so the last big swing (3 days) starts at the newest low
    const bars = path([100, 140, 100, 150, 105, 160, 110, 145], 1800, 48);
    const live = swingLeg(bars)!;
    const chain = swingChain(bars);
    expect(chain.length).toBeGreaterThan(0);
    expect(chain.length).toBeLessThanOrEqual(3);
    expect(chain.every((p) => p.time < live.from)).toBe(true);
    // oldest first, alternating highs and lows
    for (let i = 1; i < chain.length; i++) {
      expect(chain[i]!.time).toBeGreaterThan(chain[i - 1]!.time);
      expect(chain[i]!.kind).not.toBe(chain[i - 1]!.kind);
    }
    expect(swingChain(bars, 1)).toEqual(chain.slice(-1));
    expect(swingChain(bars.slice(0, 5))).toEqual([]);
  });
});
