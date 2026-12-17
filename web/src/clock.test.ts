import { describe, expect, it } from "vitest";
import { clockParts } from "./components/Clock";

describe("clockParts", () => {
  it("gives a short date and a 24 h time with seconds", () => {
    const d = new Date(2026, 11, 17, 16, 41, 6);
    expect(clockParts(d)).toEqual({ date: "Thu 17 Dec", time: "16:41:06" });
  });
  it("pads the small hours", () => {
    const d = new Date(2026, 0, 2, 0, 5, 9);
    expect(clockParts(d).time).toBe("00:05:09");
  });
});
