import { describe, expect, it } from "vitest";
import { brainLine } from "./brain";

describe("free brain line", () => {
  it("says how many questions went free", () => {
    expect(
      brainLine({ days: 7, asks: 20, free: 15, ai: 5, voice: 12, text: 8, ai_usd: 0.4, free_pct: 75 }),
    ).toBe("Last 7 days: 20 questions (12 spoken, 8 typed) · 15 answered free (75%) · 5 by the AI ($0.40)");
    expect(brainLine({ days: 7, asks: 0, free: 0, ai: 0, voice: 0, text: 0, ai_usd: 0, free_pct: null })).toBe(
      "No questions in the last 7 days yet.",
    );
  });
});
