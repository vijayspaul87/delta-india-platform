import { describe, expect, it } from "vitest";
import { clockParts } from "./components/Clock";

describe("clockParts", () => {
  it("gives a short date and a 12 h time with seconds", () => {
    const d = new Date(2026, 11, 17, 16, 41, 6);
    expect(clockParts(d)).toEqual({ date: "Thu 17 Dec", time: "4:41:06", ampm: "PM" });
  });
  it("midnight is 12 AM, noon is 12 PM", () => {
    expect(clockParts(new Date(2026, 0, 2, 0, 5, 9))).toMatchObject({ time: "12:05:09", ampm: "AM" });
    expect(clockParts(new Date(2026, 0, 2, 12, 0, 0))).toMatchObject({ time: "12:00:00", ampm: "PM" });
    expect(clockParts(new Date(2026, 0, 2, 9, 30, 0)).time).toBe("9:30:00");
  });
});
