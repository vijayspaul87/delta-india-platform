import { describe, expect, it } from "vitest";
import { storyMinutes, toneClass } from "./ChartStory";

describe("chart story", () => {
  it("reads the chart's timeframe, structure up to 4h", () => {
    expect(storyMinutes("15m")).toBe(15);
    expect(storyMinutes("1h")).toBe(60);
    expect(storyMinutes("1d")).toBe(240);
    expect(storyMinutes("nope")).toBe(15);
  });
  it("colours by who leads", () => {
    expect([toneClass(1), toneClass(-1), toneClass(0)]).toEqual(["up", "down", "flat"]);
  });
});
