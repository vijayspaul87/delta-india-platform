// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { CHART_COLORS, THEMES, applyTheme, isLight } from "./theme";

describe("themes", () => {
  it("has the neutral themes, each with chart colours", () => {
    const ids = THEMES.map(([t]) => t);
    expect(ids).toEqual(expect.arrayContaining(["neural", "soft", "compact", "paper"]));
    for (const t of ids) expect(CHART_COLORS[t].bg).toMatch(/^#/);
  });
  it("marks light backgrounds so inputs and text follow", () => {
    expect(isLight("soft") && isLight("paper") && isLight("light")).toBe(true);
    expect(isLight("neural") || isLight("compact") || isLight("black")).toBe(false);
    applyTheme("paper");
    expect(document.documentElement.dataset.theme).toBe("paper");
    expect(document.documentElement.dataset.tone).toBe("light");
    applyTheme("compact");
    expect(document.documentElement.dataset.tone).toBe("dark");
    expect(document.documentElement.dataset.look).toBeUndefined();
  });
  it("gives Neural and the Astral themes the HUD look; Astral Daylight is light", () => {
    for (const t of ["neural", "astral-nebula", "astral-solar", "astral-pulsar", "astral-day"] as const) {
      applyTheme(t);
      expect(document.documentElement.dataset.look).toBe("hud");
    }
    expect(document.documentElement.dataset.tone).toBe("light");
    expect(isLight("astral-nebula") || isLight("astral-solar") || isLight("astral-pulsar")).toBe(false);
  });
});
