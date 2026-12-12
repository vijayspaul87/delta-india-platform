import { describe, expect, it } from "vitest";
import {
  contractsForMargin,
  liquidationPrice,
  marginFor,
  outcomeAt,
  priceForRoe,
  roundToTick,
} from "./calc";

const BTC = { contract_value: "0.001", notional_type: "vanilla" };

describe("leverage maths", () => {
  it("sizes from margin, leaving room for the fee", () => {
    // 1 contract at 50,000 = 50 USD notional; at 10x needs 5 USD margin (+0.025 fee at 0.05%)
    expect(contractsForMargin(100, 10, 50000, BTC)).toBe(20);
    expect(contractsForMargin(100, 10, 50000, BTC, 0.0005)).toBe(19);
    expect(contractsForMargin(100, 20, 50000, BTC)).toBe(40);
    expect(contractsForMargin(0, 10, 50000, BTC)).toBe(0);
  });
  it("margin for a size", () => {
    expect(marginFor(20, 10, 50000, BTC)).toBeCloseTo(100);
    expect(marginFor(20, 0, 50000, BTC)).toBeNull();
  });
  it("liquidation estimate", () => {
    expect(liquidationPrice(50000, 10, 0.5, true)).toBeCloseTo(45250);
    expect(liquidationPrice(50000, 10, 0.5, false)).toBeCloseTo(54750);
  });
  it("prices for a return on margin, and back", () => {
    expect(priceForRoe(50000, 10, 20, true)).toBeCloseTo(51000); // +2% move = +20% ROE at 10x
    expect(priceForRoe(50000, 10, -10, true)).toBeCloseTo(49500);
    expect(priceForRoe(50000, 10, 20, false)).toBeCloseTo(49000);
    const o = outcomeAt(50000, 51000, 20, 10, true, BTC);
    expect(o.pnl).toBeCloseTo(20);
    expect(o.roePct).toBeCloseTo(20);
  });
  it("rounds to the tick", () => {
    expect(roundToTick(51000.26, "0.5")).toBe("51000.5");
    expect(roundToTick(3000.123, "0.05")).toBe("3000.10");
  });
});
