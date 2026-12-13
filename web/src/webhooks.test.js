import { describe as group, expect, it } from "vitest";
import { describe, messageText } from "./pages/Webhooks";
group("webhook log text", () => {
    it("describes what a message asked for", () => {
        expect(describe({ action: "buy", size: 2, symbol: "BTCUSD", type: "market" })).toBe("buy 2 BTCUSD");
        expect(describe({ action: "sell", size: 1, symbol: "ETHUSD", type: "limit", price: "3000" })).toBe("sell 1 ETHUSD @ 3000");
        expect(describe({ action: "close", size: 1, symbol: "BTCUSD" })).toBe("close BTCUSD");
        expect(describe({ action: "close", percent: 50, symbol: "BTCUSD" })).toBe("close 50% BTCUSD");
        expect(describe({ text: "not json" })).toBe("not json");
        expect(describe(null)).toBe("");
    });
    it("prints the message as readable JSON with placeholders intact", () => {
        const t = messageText({ secret: "s", action: "{{strategy.order.action}}" });
        expect(JSON.parse(t)).toEqual({ secret: "s", action: "{{strategy.order.action}}" });
        expect(t).toContain("\n");
    });
});
