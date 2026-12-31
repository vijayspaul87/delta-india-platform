import { describe, expect, it } from "vitest";
import { isOne, NOISE, setOne, startOne } from "./oneSignal";

const store = (init: Record<string, string> = {}) => {
  const m = new Map(Object.entries(init));
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  };
};
const lit = (s: ReturnType<typeof store>) => Object.keys(NOISE).filter((k) => s.getItem(k) === "1");

describe("one signal", () => {
  it("is how a device starts, once", () => {
    const s = store({ "ta.chart.smc": "1", "ta.chart.box": "0" });
    startOne(s);
    expect(isOne(s)).toBe(true);
    s.setItem("ta.chart.smc", "1");
    startOne(s);
    expect(isOne(s)).toBe(false); // your later choice stays
  });

  it("brings back exactly the layers you had", () => {
    const s = store({ "ta.chart.smc": "1", "ta.chart.zones": "0", "ta.chart.patterns": "0" });
    setOne(true, s);
    setOne(true, s); // twice does not forget them
    expect(lit(s)).toEqual([]);
    setOne(false, s);
    expect(lit(s)).toContain("ta.chart.smc");
    expect(lit(s)).not.toContain("ta.chart.zones");
    expect(lit(s)).not.toContain("ta.chart.patterns");
    const before = lit(s);
    setOne(false, s);
    expect(lit(s)).toEqual(before);
  });

  it("with nothing remembered, the usual layers", () => {
    const s = store(Object.fromEntries(Object.keys(NOISE).map((k) => [k, "0"])));
    setOne(false, s);
    expect(lit(s)).toEqual(Object.keys(NOISE).filter((k) => NOISE[k]));
  });
});
