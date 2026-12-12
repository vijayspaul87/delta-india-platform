import { describe, expect, it } from "vitest";
import {
  hitDistance,
  logicalToTime,
  timeToLogical,
} from "./indicator/drawings";

const times = [0, 60, 120, 180];

describe("drawings", () => {
  it("maps times to fractional bar indexes and back, extrapolating", () => {
    expect(timeToLogical(90, times, 60)).toBe(1.5);
    expect(timeToLogical(300, times, 60)).toBe(5);
    expect(timeToLogical(-60, times, 60)).toBe(-1);
    for (const l of [-2, 0.25, 2.5, 7])
      expect(
        timeToLogical(logicalToTime(l, times, 60)!, times, 60),
      ).toBeCloseTo(l);
    expect(timeToLogical(10, [], 60)).toBeNull();
  });
  it("hit-tests lines and boxes in pixels", () => {
    expect(hitDistance("hline", { x: 50, y: 103 }, { x: 0, y: 100 })).toBe(3);
    expect(
      hitDistance("trend", { x: 5, y: 9 }, { x: 0, y: 0 }, { x: 10, y: 10 }),
    ).toBeCloseTo(Math.SQRT2 * 2);
    expect(
      hitDistance("box", { x: 5, y: 5 }, { x: 0, y: 0 }, { x: 10, y: 10 }),
    ).toBe(0);
    expect(
      hitDistance("box", { x: 14, y: 5 }, { x: 0, y: 0 }, { x: 10, y: 10 }),
    ).toBe(4);
    expect(hitDistance("trend", { x: 1, y: 1 }, { x: 0, y: 0 })).toBe(Infinity);
  });
});
