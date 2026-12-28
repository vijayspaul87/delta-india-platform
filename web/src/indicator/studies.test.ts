import { describe, expect, it } from "vitest";
import { MACD_COLORS as C, macd, rsi } from "./studies";

describe("RSI (ta.rsi)", () => {
  it("is na until the window fills, 100 with no losses, 0 with no gains", () => {
    const up = Array.from({ length: 20 }, (_, i) => 100 + i);
    const r = rsi(up, 14);
    expect(Number.isNaN(r[13]!)).toBe(true);
    expect(r[14]).toBe(100);
    expect(rsi(up.map((v) => 300 - v), 14)[19]).toBe(0);
  });
  it("matches a hand-computed Wilder RSI", () => {
    // alternating +2 / -1: avg gain 1 per bar-pair... check the formula on a small window
    const close = [10, 12, 11, 13, 12, 14];
    const r = rsi(close, 2);
    // changes: +2 -1 +2 -1 +2 ; seed at i=2: gain (2+0)/2=1, loss (0+1)/2=0.5
    // i=3: gain .5*2+.5*1=1.5, loss .5*0+.5*.5=.25 -> rs 6 -> 85.714
    expect(r[2]).toBeCloseTo(100 - 100 / (1 + 1 / 0.5));
    expect(r[3]).toBeCloseTo(100 - 100 / (1 + 1.5 / 0.25));
  });
});

describe("MACD (CM_Ult_MacD_MTF)", () => {
  const close = Array.from({ length: 160 }, (_, i) => 100 + 10 * Math.sin(i / 12));
  const r = macd(close);
  it("starts once the slow average and the signal line exist", () => {
    expect(r[32]).toBeNull(); // 26 + 9 - 1 candles
    expect(r[33]).not.toBeNull();
    expect(macd(Array(60).fill(5))[59]).toMatchObject({ macd: 0, signal: 0, hist: 0, cross: null });
  });
  it("the signal is the simple average of the last 9 MACD values", () => {
    const last9 = r.slice(-9).map((p) => p!.macd);
    expect(r[159]!.signal).toBeCloseTo(last9.reduce((a, b) => a + b) / 9);
  });
  it("colours and crosses follow the histogram", () => {
    let ups = 0;
    let downs = 0;
    for (let i = 34; i < r.length; i++) {
      const [a, b] = [r[i - 1]!, r[i]!];
      expect(b.line).toBe(b.hist >= 0 ? C.up : C.down);
      expect(b.bar).toBe(
        b.hist > 0 ? (b.hist < a.hist ? C.histUpWeak : C.histUp) : b.hist > a.hist ? C.histDownWeak : C.histDown,
      );
      expect(b.cross).toBe(a.hist < 0 && b.hist >= 0 ? "up" : a.hist >= 0 && b.hist < 0 ? "down" : null);
      if (b.cross === "up") ups++;
      if (b.cross === "down") downs++;
    }
    expect(ups).toBeGreaterThan(0);
    expect(downs).toBeGreaterThan(0);
  });
});
