import { describe, expect, it } from "vitest";
import { contractsForMargin, contractsForRisk, liquidationPrice, marginFor, outcomeAt, priceForRoe, rewardRisk, roundDownToStep, roundToTick, takeProfitForRatio, } from "./calc";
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
describe("lots, risk sizing and reward:risk", () => {
    it("rounds down to lots", () => {
        expect(roundDownToStep(1499, 500)).toBe(1000);
        expect(roundDownToStep(1500, 500)).toBe(1500);
        expect(roundDownToStep(7, 1)).toBe(7);
    });
    it("sizes from risk and stop distance", () => {
        // stop 100 USD away, 0.001 BTC per contract: 0.1 USD per contract; 60 USD -> 600 -> 500
        expect(contractsForRisk(60, 50000, 49900, BTC, 500)).toBe(500);
        expect(contractsForRisk(60, 50000, 49900, BTC, 1)).toBe(600);
        expect(contractsForRisk(60, 50000, 50000, BTC, 1)).toBe(0);
    });
    it("1:2 take-profit for longs and shorts", () => {
        expect(takeProfitForRatio(50000, 49900, 2)).toBe(50200);
        expect(takeProfitForRatio(50000, 50100, 2)).toBe(49800);
    });
    it("fees shrink the reward:risk", () => {
        const rr = rewardRisk(50000, 49900, 50200, 0.0005);
        expect(rr.gross).toBeCloseTo(2);
        // risk 100 + 49.95 fees, reward 200 - 50.05 fees
        expect(rr.net).toBeCloseTo((200 - 50.05) / (100 + 49.95), 3);
    });
});
