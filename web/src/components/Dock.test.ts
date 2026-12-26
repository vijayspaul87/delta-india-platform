// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { dockPlace } from "./Dock";

describe("the pop-out button", () => {
  it("is on every page but Jarvis's own", () => {
    expect(dockPlace("/jarvis")).toBeNull();
    for (const p of ["/", "/bot", "/positions", "/news", "/settings"]) expect(dockPlace(p)).toBe("page");
  });
  it("keeps clear of the chart and of Short / Long", () => {
    expect(dockPlace("/chart/BTCUSD")).toBe("corner");
    expect(dockPlace("/multichart/full")).toBe("multi");
    expect(dockPlace("/multichart")).toBe("bar");
    expect(dockPlace("/trade/XAUTUSD")).toBe("bar");
  });
});
