import { describe, expect, it } from "vitest";
import { tradeOverlay, type ChartTrade } from "./indicator/trades";

const t = (o: Partial<ChartTrade>): ChartTrade => ({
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
  it("an entry marker and one connector (dots, bold result) per closed trade", () => {
    const { markers, segments } = tradeOverlay([t({})], 5);
    expect(markers.map((m) => [m.time, m.shape, m.text])).toEqual([
      [Date.parse("2026-12-12T09:00:00Z") / 1000, "arrowUp", "L2"],
    ]);
    expect(segments).toHaveLength(1);
    expect(segments[0]!.color).toBe("#2ec4a0");
    expect(segments[0]!.label).toBe("+0.76");
    expect(segments[0]!.to).toBe(Date.parse("2026-12-12T09:20:00Z") / 1000);
  });
  it("losses are red; shorts point down; open trades have no exit", () => {
    const loss = tradeOverlay([t({ side: "short", net: "-1.5" })], 1);
    expect(loss.markers[0]!.shape).toBe("arrowDown");
    expect(loss.segments[0]!.label).toBe("-1.50");
    // no prices: the exit is a marker
    const bare = tradeOverlay([t({ exit_price: null })], 1);
    expect(bare.markers[1]!.text).toBe("+0.76");
    expect(loss.segments[0]!.color).toBe("#ff5f6d");
    const open = tradeOverlay(
      [t({ status: "open", closed_at: null, net: null })],
      1,
    );
    expect(open.markers).toHaveLength(1);
    expect(open.segments).toHaveLength(0);
  });
  it("on 7m the line lands on candles that exist (counted from midnight UTC)", () => {
    const { markers, segments } = tradeOverlay([t({})], 7);
    // 77 x 7m = 08:59, 80 x 7m = 09:20
    expect(markers[0]!.time).toBe(Date.parse("2026-12-12T08:59:00Z") / 1000);
    expect(segments[0]!.to).toBe(Date.parse("2026-12-12T09:20:00Z") / 1000);
  });
  it("on a high timeframe the trades inside one candle are one mark with their sum", () => {
    const three = [t({}), t({ net: "-3" }), t({ side: "short", net: "1" })];
    const { markers, segments } = tradeOverlay(three, 240);
    expect(segments).toEqual([]);
    expect(markers.map((m) => [m.time, m.text, m.color])).toEqual([
      [Date.parse("2026-12-12T08:00:00Z") / 1000, "3 trades -1.24", "#ff5f6d"],
    ]);
  });
  it("entries on one candle are one arrow, results on one candle one sum", () => {
    const a = t({});
    const b = t({ opened_at: "2026-12-12T09:04:00Z", net: "-2" });
    const { markers, segments } = tradeOverlay([a, b], 5);
    expect(markers.map((m) => m.text)).toEqual(["L4 (2 trades)"]);
    expect(segments.map((s) => [s.label, s.labelColor])).toEqual([
      ["2 trades -1.24", "#ff5f6d"],
      ["", undefined],
    ]);
  });
});
