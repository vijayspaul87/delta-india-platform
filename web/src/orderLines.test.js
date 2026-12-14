import { describe, expect, it } from "vitest";
import { lineAt, orderLines, roundToTick, SL_COLOR, TP_COLOR, } from "./orderLines";
const base = {
    client_order_id: null,
    origin: "manual",
    symbol: "BTCUSD",
    size: "10",
    unfilled_size: "10",
    reduce_only: true,
    post_only: false,
    time_in_force: "gtc",
    state: "open",
    created_at: "",
    updated_at: "",
    limit_price: null,
    stop_price: null,
    stop_order_type: null,
};
describe("order lines on the chart", () => {
    it("SL and TP legs are labelled, coloured and draggable by their trigger price", () => {
        const lines = orderLines([
            {
                ...base,
                id: 1,
                side: "sell",
                order_type: "market_order",
                stop_order_type: "stop_loss_order",
                stop_price: "47463.5",
            },
            {
                ...base,
                id: 2,
                side: "sell",
                order_type: "limit_order",
                stop_order_type: "take_profit_order",
                stop_price: "48963.5",
                limit_price: "48960",
            },
            {
                ...base,
                id: 3,
                side: "buy",
                order_type: "limit_order",
                limit_price: "47000",
                symbol: "ETHUSD",
            },
        ], "BTCUSD");
        expect(lines.map((l) => [l.title, l.color, l.drag?.field])).toEqual([
            ["SL 10", SL_COLOR, "stop_price"],
            ["TP 10", TP_COLOR, "stop_price"],
        ]);
    });
    it("a pending entry: its limit is draggable, the SL / TP it gets on fill are shown only", () => {
        const lines = orderLines([
            {
                ...base,
                id: 4,
                side: "buy",
                order_type: "limit_order",
                limit_price: "47500",
                reduce_only: false,
                bracket_stop_loss_price: "47200",
                bracket_take_profit_price: "48100",
            },
        ], "BTCUSD");
        expect(lines.map((l) => [l.title, Boolean(l.drag)])).toEqual([
            ["buy limit 10", true],
            ["SL on fill", false],
            ["TP on fill", false],
        ]);
    });
    it("picks the nearest draggable line within a few pixels", () => {
        const lines = orderLines([
            {
                ...base,
                id: 1,
                side: "sell",
                order_type: "market_order",
                stop_order_type: "stop_loss_order",
                stop_price: "100",
            },
            {
                ...base,
                id: 2,
                side: "sell",
                order_type: "market_order",
                stop_order_type: "take_profit_order",
                stop_price: "110",
            },
        ], "BTCUSD");
        const toY = (p) => 1000 - p * 5; // 100 -> 500 px, 110 -> 450 px
        expect(lineAt(lines, 503, toY)?.drag?.orderId).toBe(1);
        expect(lineAt(lines, 452, toY)?.drag?.orderId).toBe(2);
        expect(lineAt(lines, 475, toY)).toBeNull(); // between the two: nothing grabbed
    });
    it("rounds a dragged price to the tick", () => {
        expect(roundToTick(47463.37, 0.5)).toBe(47463.5);
        expect(roundToTick(3012.344, 0.05)).toBe(3012.35);
    });
});
