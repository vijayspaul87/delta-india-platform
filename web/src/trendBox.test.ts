import { describe, expect, it } from "vitest";
import { patternWords, spanWords, trendWords } from "./trendBox";

const o = { bars: 400, minutes: 7, enough: true };

describe("the trend box in words", () => {
  it("the big and the short trend, each on its own (the owner's 7m chart, 30 Dec)", () => {
    expect(trendWords(0.049, "up", o)).toEqual({ big: "down", pct: 95, span: "about 2 days", now: "up" });
    expect(trendWords(0.5, "up", o).big).toBe("mixed");
  });
  it("does not call a trend from too few candles", () => {
    expect(trendWords(0, "down", { ...o, enough: false }).big).toBeNull();
  });
  it("names the time it looks back over", () => {
    expect(spanWords(400)).toBe("about 7 hours");
    expect(spanWords(60)).toBe("about 1 hour");
    expect(spanWords(400 * 60)).toBe("about 17 days");
  });
  it("says what a pattern suggests, or to ignore it", () => {
    expect(patternWords({ side: "buy", status: "stop" }, "1")).toBe("failed, ignore it");
    expect(patternWords({ side: "sell", status: "running" }, "1")).toBe("suggests SELL");
    expect(patternWords({ side: "buy", status: "forming" }, "48,900.0")).toBe("wait: BUY only after a close above 48,900.0");
  });
});
