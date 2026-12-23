// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { planText } from "./components/AiSpend";

describe("Claude plan pill", () => {
  it("shows the busiest window and lists every window and today's use", () => {
    const soon = Date.now() / 1000 + 90 * 60;
    const p = planText({
      windows: [
        { name: "5h", used: 23.4, resets_at: soon, status: "allowed" },
        { name: "week", used: 41, resets_at: null, status: "allowed" },
      ],
      top: { name: "week", used: 41, resets_at: null, status: "allowed" },
      seen_at: 1,
      today: { calls: 12, input: 30_000, output: 6_000, cache_read: 0, api_usd: 0.84 },
    });
    expect(p.label).toBe("Claude week 41%");
    expect(p.pct).toBe(41);
    expect(p.title).toContain("5h: 23% used · resets in 2 h");
    expect(p.title).toContain("Today: 12 calls, 36k tokens (about $0.84 if it were the API)");
  });

  it("says so before the first call reported a window", () => {
    const p = planText({ windows: [], top: null, seen_at: null, today: null });
    expect(p.label).toBe("Claude plan");
    expect(p.pct).toBe(0);
    expect(p.title).toContain("no usage reported yet");
  });
});
