import { describe, expect, it } from "vitest";
import { inrText } from "./inr";
describe("rupees next to dollars", () => {
    it("Indian grouping, sign only when asked, nothing without a rate", () => {
        expect(inrText("10250", 85.2)).toBe("≈ ₹8,73,300");
        expect(inrText(70, 83.5, true)).toBe("≈ +₹5,845");
        expect(inrText("-12.3", 84)).toBe("≈ -₹1,033");
        expect(inrText(0, 85, true)).toBe("≈ ₹0");
        expect(inrText(70, null)).toBe("");
        expect(inrText(undefined, 85)).toBe("");
        expect(inrText("abc", 85)).toBe("");
    });
});
