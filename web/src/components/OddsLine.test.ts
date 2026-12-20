import { describe, expect, it } from "vitest";
import type { Odds } from "../api";
import { betterSide, firstAskIn, needsAsk, oddsText, rrNowText, sideBrief } from "./OddsLine";

describe("odds line", () => {
  it("reads the Time Machine result in plain words", () => {
    const o = {
      replays: 10000, hours: 8, rr: 2, target_first: 31.2, stop_first: 51.6, neither: 17.2,
      green: 40, avg_r: -0.08, verdict: "Leans toward the stop", text: "",
      history: { days: 60, target: 18, stop: 30, neither: 12, avg_r: -0.1 },
    } satisfies Odds;
    expect(oddsText(o)).toBe(
      "Leans toward the stop · target first 31% · stop first 52% · still open 17% after 8 h · average \u22120.08R",
    );
    expect(oddsText({ ...o, avg_r: 0.2 })).toContain("average +0.20R");
  });
  it("shows reward : risk from the price now only when known", () => {
    expect(rrNowText("1.5")).toBe("Reward : risk from the price now: 1 : 1.50");
    expect(rrNowText(null)).toBeNull();
    expect(rrNowText(undefined)).toBeNull();
  });
  it("reads the server's percentages as percentages (41.3 is 41%, never 4130%)", () => {
    const o = {
      replays: 10000, hours: 8, rr: 2, target_first: 41.3, stop_first: 47.9, neither: 10.8,
      green: 45, avg_r: 0.02, verdict: "No real edge either way: close to a coin flip", text: "",
      history: { days: 60, target: 25, stop: 29, neither: 6, avg_r: 0.01 },
    } satisfies Odds;
    expect(oddsText(o)).toContain("target first 41% · stop first 48% · still open 11%");
  });
});

const side = (avg_r: number, verdict: string, target_first = 40): Odds => ({
  replays: 10000, hours: 8, rr: 2, target_first, stop_first: 50, neither: 10, green: 40,
  avg_r, verdict, text: "", history: { days: 0, target: 0, stop: 0, neither: 0, avg_r: null },
});

describe("both sides on the chart card", () => {
  it("one short phrase per side", () => {
    expect(sideBrief(side(-0.08, "Leans toward the stop", 31.2))).toBe(
      "target first 31% · avg \u22120.08R · leans to the stop",
    );
    expect(sideBrief(side(0.01, "No real edge either way: close to a coin flip"))).toBe(
      "target first 40% · avg +0.01R · coin flip",
    );
    expect(sideBrief(side(0.3, "Strongly toward the target"))).toContain("strongly to the target");
  });
  it("marks a better side only by a real margin", () => {
    const b = (l: number, s: number) => ({ hours: 8, long: side(l, ""), short: side(s, "") });
    expect(betterSide(b(0.1, 0.0))).toBe("long");
    expect(betterSide(b(-0.2, 0.0))).toBe("short");
    expect(betterSide(b(0.02, 0.0))).toBeNull();
  });
  it("asks again only when the symbol changes or a distance moves 5%+, not on every tick", () => {
    const p = { symbol: "BTCUSD", slPts: 250, tpPts: 500 };
    expect(needsAsk(null, p)).toBe(true);
    expect(needsAsk(p, { ...p, slPts: 251.3, tpPts: 502.6 })).toBe(false); // price ticked
    expect(needsAsk(p, { ...p, slPts: 249.0 })).toBe(false); // 249 <-> 250 flip
    expect(needsAsk(p, { ...p, slPts: 300 })).toBe(true); // SL picked from a level
    expect(needsAsk(p, { ...p, tpPts: 400 })).toBe(true);
    expect(needsAsk(p, { ...p, symbol: "XAUTUSD" })).toBe(true);
    expect(needsAsk(p, { ...p, slPts: 0 })).toBe(false);
    expect(needsAsk(null, { ...p, symbol: "" })).toBe(false);
  });
  it("a remounted card reuses a fresh answer for the same plan", () => {
    const p = { symbol: "BTCUSD", slPts: 250, tpPts: 500 };
    expect(firstAskIn(undefined, p, 30_000, 1000)).toBe(800);
    expect(firstAskIn({ plan: p, at: 0 }, p, 30_000, 10_000)).toBe(20_000);
    expect(firstAskIn({ plan: p, at: 0 }, p, 30_000, 40_000)).toBe(800); // stale
    expect(firstAskIn({ plan: p, at: 0 }, { ...p, slPts: 400 }, 30_000, 10_000)).toBe(800);
  });
});
