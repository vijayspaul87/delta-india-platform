import { describe, expect, it } from "vitest";
import {
  bookState,
  exitsText,
  fmtR,
  liveBlock,
  liveConfirmText,
} from "./components/AutopilotPanel";

describe("autopilot panel helpers", () => {
  it("formats R with its sign", () => {
    expect(fmtR(1.254)).toBe("+1.25R");
    expect(fmtR("-0.5")).toBe("−0.50R");
    expect(fmtR(null)).toBe("—");
  });
  it("says the exits in plain words", () => {
    expect(
      exitsText({
        tp_r: 3,
        be_r: 1,
        trail_after_r: 1.5,
        trail_atr: 1.5,
        max_hold_min: 720,
      }),
    ).toBe(
      "target 3R · stop to entry at +1R · trail 1.5 ATR from +1.5R · time stop 12 h",
    );
    expect(
      exitsText({
        tp_r: 2,
        be_r: 0,
        trail_after_r: 0,
        trail_atr: 1.5,
        max_hold_min: 480,
      }),
    ).toBe("target 2R · no break-even · no trailing · time stop 8 h");
  });
  it("knows off, paused and paper books", () => {
    const now = Date.parse("2026-12-17T10:00:00Z");
    expect(bookState({ mode: "off", paused_until: null }, now)).toBe("OFF");
    expect(
      bookState({ mode: "paper", paused_until: "2026-12-17T12:00:00Z" }, now),
    ).toBe("PAUSED");
    expect(
      bookState({ mode: "paper", paused_until: "2026-12-17T08:00:00Z" }, now),
    ).toBe("PAPER");
    expect(bookState({ mode: "live", paused_until: null }, now)).toBe("LIVE");
  });
  it("opens LIVE only when every readiness check passes, and says it is real", () => {
    const ready = { ready: true, checks: [] };
    const notReady = { ready: false, checks: [] };
    expect(liveBlock({ mode: "paper", ready: notReady })).toMatch(/readiness/);
    expect(liveBlock({ mode: "paper", ready })).toBeNull();
    expect(liveBlock({ mode: "live", ready: notReady })).toBeNull();
    const t = liveConfirmText({ label: "Bitcoin", risk_usd: "5", max_trades_day: 3 });
    expect(t).toMatch(/REAL orders/);
    expect(t).toMatch(/\$5\.00 a trade, max 3 a day/);
  });
});

describe("autopilot distances in each symbol's units", () => {
  it("counts BTC in points and gold in pips", async () => {
    const { units } = await import("./components/AutopilotPanel");
    expect(units(1000, "points")).toBe("1,000 pts");
    expect(units(10000, "pips")).toBe("10,000 pips");
    expect(units(null, "pips")).toBe("—");
  });
});
