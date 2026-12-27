// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { callOf, clampPos } from "./ChartChat";

describe("chart chat", () => {
  it("finds the call an answer makes", () => {
    expect(callOf("**SELL** below 2650, stop 2662, target 2626")).toBe("SELL");
    expect(callOf("My call: WAIT. Then BUY on a retest")).toBe("WAIT");
    // naming the choices is no call (this once put BUY on a status text)
    expect(callOf("asked every 10 min; a BUY / SELL goes to the phone")).toBeNull();
    expect(callOf("You asked BUY, SELL or WAIT. **WAIT**")).toBe("WAIT");
    expect(callOf("the trend is up, buying looks fine")).toBeNull(); // only the capital call
  });
  it("keeps the window on the screen", () => {
    expect(clampPos({ x: 2000, y: 2000 }, 380, 480, 1280, 800)).toEqual({
      x: 1232,
      y: 760,
    });
    expect(clampPos({ x: -1000, y: -50 }, 380, 480, 1280, 800)).toEqual({
      x: -332,
      y: 0,
    });
    expect(clampPos({ x: 100, y: 100 }, 380, 480, 1280, 800)).toEqual({
      x: 100,
      y: 100,
    });
  });
});

