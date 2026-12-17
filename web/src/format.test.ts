import { describe, expect, it } from "vitest";
import { decimalsOf, deviceName, duration, fmt, num, pct, price, rate, signed } from "./format";

describe("format", () => {
  it("parses decimal strings", () => {
    expect(num("0.2505000")).toBe(0.2505);
    expect(num(null)).toBeNull();
    expect(num("abc")).toBeNull();
  });
  it("formats numbers", () => {
    expect(fmt("1234.5")).toBe("1,234.50");
    expect(fmt(null)).toBe("—");
    expect(signed("3")).toBe("+3.00");
    expect(signed(-3)).toBe("-3.00");
    expect(pct("11.1111")).toBe("+11.11%");
    expect(rate("0.0005")).toBe("0.05%");
    expect(rate("0.0001")).toBe("0.01%");
  });
  it("prices follow the tick size", () => {
    expect(decimalsOf("0.5")).toBe(1);
    expect(decimalsOf("0.05")).toBe(2);
    expect(decimalsOf("1")).toBe(0);
    expect(decimalsOf("0.10")).toBe(1);
    expect(decimalsOf(1e-7)).toBe(7);
    expect(price("50000", "0.5")).toBe("50,000.0");
  });
  it("durations and devices", () => {
    expect(duration(42)).toBe("42s");
    expect(duration(3725)).toBe("1h 2m");
    expect(duration(90000)).toBe("1d 1h");
    expect(deviceName("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit Version/17.0 Mobile Safari/604.1")).toBe(
      "Safari on iPhone/iPad",
    );
    expect(deviceName("Mozilla/5.0 (Linux; Android 14) AppleWebKit Chrome/131 Mobile Safari/537.36")).toBe("Chrome on Android");
    expect(deviceName(null)).toBe("unknown device");
  });
});

describe("outcome", () => {
  it("adds Risk's reason or the exchange's error", async () => {
    const { outcome } = await import("./format");
    expect(outcome({ status: "done" })).toBe("done");
    expect(outcome({ status: "rejected", reject_reason: "max size" })).toBe("rejected (max size)");
    expect(outcome({ status: "failed", error: "bad_schema" })).toBe("failed (bad_schema)");
  });
});

describe("outcome: Delta codes in plain words", () => {
  it("explains a stop that would trigger at once", async () => {
    const { outcome } = await import("./format");
    expect(
      outcome({ status: "failed", error: "Delta API error 400: immediate_execution_stop_order: {...}" }),
    ).toBe("failed (price is already past that stop, it would trigger at once)");
  });
});
