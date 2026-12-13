import { describe, expect, it } from "vitest";
import { baseResolution, bucketStart } from "./chartTime";
describe("chart timeframes", () => {
    it("builds unstored timeframes from the largest stored one that divides them", () => {
        const stored = ["1m", "5m", "1h"];
        expect(baseResolution("1m", stored)).toBe("1m");
        expect(baseResolution("7m", stored)).toBe("1m");
        expect(baseResolution("15m", stored)).toBe("5m");
        expect(baseResolution("1d", stored)).toBe("1h");
        expect(baseResolution("7m", ["5m"])).toBeUndefined();
    });
    it("aligns bars to midnight UTC", () => {
        const day = Date.UTC(2026, 11, 10) / 1000;
        expect(bucketStart(day + 1436 * 60, 7)).toBe(day + 1435 * 60); // last 7m bar of the day
        expect(bucketStart(day + 86400 + 180, 7)).toBe(day + 86400);
        expect(bucketStart(day + 3 * 3600 + 59, 60)).toBe(day + 3 * 3600);
    });
});
describe("live candles into built timeframes", () => {
    const c = (time, o, h, l, cl) => ({
        time, open: String(o), high: String(h), low: String(l), close: String(cl), volume: "1",
    }); // prettier-ignore
    it("widens the current 7m bar, starts the next one, ignores older", async () => {
        const { mergeBase } = await import("./chartTime");
        const day = Date.UTC(2026, 11, 10) / 1000;
        const bars = [c(day, 100, 105, 99, 101)];
        const same = mergeBase(bars, c(day + 360, 101, 107, 100, 106), 7);
        expect(same).toHaveLength(1);
        expect([same[0].open, same[0].high, same[0].low, same[0].close]).toEqual(["100", "107", "99", "106"]);
        const next = mergeBase(bars, c(day + 420, 106, 108, 105, 107), 7);
        expect(next.map((b) => b.time)).toEqual([day, day + 420]);
        expect(mergeBase(bars, c(day - 60, 1, 1, 1, 1), 7)).toBe(bars);
    });
});
