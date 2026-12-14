import { describe, expect, it } from "vitest";
import { tradeOverlay } from "./indicator/trades";
const t = (o) => ({
    key: "k",
    side: "long",
    status: "closed",
    size: "2",
    entry_price: "100",
    exit_price: "110",
    opened_at: "2026-12-12T09:03:30Z",
    closed_at: "2026-12-12T09:20:10Z",
    net: "0.76",
    ...o,
});
describe("trade overlay", () => {
    it("two markers and one connector per closed trade, on bar starts", () => {
        const { markers, segments } = tradeOverlay([t({})], 5);
        expect(markers.map((m) => [m.time, m.shape, m.text])).toEqual([
            [Date.parse("2026-12-12T09:00:00Z") / 1000, "arrowUp", "L2"],
            [Date.parse("2026-12-12T09:20:00Z") / 1000, "circle", "+0.76"],
        ]);
        expect(segments).toHaveLength(1);
        expect(segments[0].color).toBe("#2ec4a0");
    });
    it("losses are red; shorts point down; open trades have no exit", () => {
        const loss = tradeOverlay([t({ side: "short", net: "-1.5" })], 1);
        expect(loss.markers[0].shape).toBe("arrowDown");
        expect(loss.markers[1].text).toBe("-1.50");
        expect(loss.segments[0].color).toBe("#ff5f6d");
        const open = tradeOverlay([t({ status: "open", closed_at: null, net: null })], 1);
        expect(open.markers).toHaveLength(1);
        expect(open.segments).toHaveLength(0);
    });
});
