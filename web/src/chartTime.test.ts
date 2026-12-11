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
