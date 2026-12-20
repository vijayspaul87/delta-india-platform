import { describe, expect, it } from "vitest";
import type { Odds } from "../api";
import { oddsText, rrNowText } from "./OddsLine";

describe("odds line", () => {
  it("reads the Time Machine result in plain words", () => {
    const o = {
      replays: 10000, hours: 8, rr: 2, target_first: 0.31, stop_first: 0.52, neither: 0.17,
      green: 0.4, avg_r: -0.08, verdict: "Leans toward the stop", text: "",
      history: { days: 60, target: 18, stop: 30, neither: 12, avg_r: -0.1 },
    } satisfies Odds;
    expect(oddsText(o)).toBe(
      "Leans toward the stop · target first 31% · stop first 52% · still open 17% after 8 h · average -0.08R",
    );
    expect(oddsText({ ...o, avg_r: 0.2 })).toContain("average +0.20R");
  });
  it("shows reward : risk from the price now only when known", () => {
    expect(rrNowText("1.5")).toBe("Reward : risk from the price now: 1 : 1.50");
    expect(rrNowText(null)).toBeNull();
    expect(rrNowText(undefined)).toBeNull();
  });
});
