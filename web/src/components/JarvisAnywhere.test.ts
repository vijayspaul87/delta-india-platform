// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { anywhereRuns } from "./JarvisAnywhere";

describe("anywhereRuns", () => {
  it("listens on every screen but Jarvis's own, only with Always listening on", () => {
    expect(anywhereRuns("/trade/BTCUSD", true, true)).toBe(true);
    expect(anywhereRuns("/chart", true, true)).toBe(true);
    expect(anywhereRuns("/jarvis", true, true)).toBe(false); // the screen has its own listener
    expect(anywhereRuns("/positions", false, true)).toBe(false);
    expect(anywhereRuns("/positions", true, false)).toBe(false); // the browser cannot listen
  });
});
