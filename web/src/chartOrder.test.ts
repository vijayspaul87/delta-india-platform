// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { usd } from "./components/ChartOrderCard";

describe("order card money", () => {
  it("signs profits and losses, zero has no sign", () => {
    expect(usd(12.3)).toBe("+$12.30");
    expect(usd(-4.1)).toBe("−$4.10");
    expect(usd(-0.001)).toBe("$0.00");
    expect(usd(null)).toBe("—");
  });
});
