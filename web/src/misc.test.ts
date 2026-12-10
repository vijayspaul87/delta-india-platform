import { describe, expect, it } from "vitest";
import { shouldLock } from "./lock";
import { bounds } from "./pages/History";
import { diffLimits } from "./pages/Risk";
import { match } from "./router";
import { fillMarkers } from "./pages/Charts";
import type { Fill } from "./api";

describe("router.match", () => {
  it("matches params and optional params", () => {
    expect(match("/trade/:symbol?", "/trade")).toEqual({});
    expect(match("/trade/:symbol?", "/trade/BTCUSD")).toEqual({ symbol: "BTCUSD" });
    expect(match("/history/:tab?", "/history/fills")).toEqual({ tab: "fills" });
    expect(match("/trade/:symbol?", "/orders")).toBeNull();
    expect(match("/trade/:symbol?", "/trade/a/b")).toBeNull();
  });
});

describe("idle lock", () => {
  it("locks after the idle time", () => {
    expect(shouldLock(0, 14 * 60_000, 15)).toBe(false);
    expect(shouldLock(0, 15 * 60_000, 15)).toBe(true);
  });
});

describe("history date bounds", () => {
  it("to is inclusive of the whole day", () => {
    const b = bounds({ from: "2026-12-01", to: "2026-12-01" });
    expect(new Date(b.until!).getTime() - new Date(b.since!).getTime()).toBe(86_400_000);
    expect(bounds({ from: "", to: "" })).toEqual({ since: undefined, until: undefined });
  });
});

describe("risk limit diff", () => {
  const orig = { max_order_size: 500, pnl_asset: "USD", correlation_groups: { g: { symbols: ["A"] } } };
  it("sends only changed fields with the right types", () => {
    const form = { max_order_size: "400", pnl_asset: "USD", correlation_groups: '{"g":{"symbols":["A"]}}' };
    expect(diffLimits(orig, form)).toEqual({ changes: { max_order_size: 400 }, errors: [] });
  });
  it("rejects bad numbers and JSON", () => {
    const r = diffLimits(orig, { max_order_size: "abc", pnl_asset: "USD", correlation_groups: "{" });
    expect(r.errors).toHaveLength(2);
  });
});

describe("chart markers", () => {
  it("puts fills on their bar, buys below and sells above", () => {
    const f = (ts: string, side: "buy" | "sell") => ({ ts, side, size: "2", price: "100" }) as unknown as Fill;
    const m = fillMarkers([f("2026-12-01T00:01:30Z", "sell"), f("2026-12-01T00:00:10Z", "buy")], 60);
    expect(m.map((x) => [x.time, x.position, x.shape])).toEqual([
      [Date.UTC(2026, 11, 1, 0, 0) / 1000, "belowBar", "arrowUp"],
      [Date.UTC(2026, 11, 1, 0, 1) / 1000, "aboveBar", "arrowDown"],
    ]);
  });
});
