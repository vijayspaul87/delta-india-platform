import { describe, expect, it } from "vitest";
import { rsi } from "./studies";
describe("RSI (ta.rsi)", () => {
    it("is na until the window fills, 100 with no losses, 0 with no gains", () => {
        const up = Array.from({ length: 20 }, (_, i) => 100 + i);
        const r = rsi(up, 14);
        expect(Number.isNaN(r[13])).toBe(true);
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
