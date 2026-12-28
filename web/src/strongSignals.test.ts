import { describe, expect, it } from "vitest";
import { onChart, thinLabels } from "./indicator/labels";
import { strongLines, strongMarkers, type StrongSignal } from "./strongSignals";

const sig = (p: Partial<StrongSignal>): StrongSignal => ({
  kind: "strong", strategy: "STRONG alerts (4h, trailing)", time: 3700, side: "buy", call: "BUY",
  status: "open", entry: 87500, stop0: 86900, stop: 86900, trail_from: 88900, trail_points: 2000,
  exit: null, exit_time: null, r: null, why: null, ...p,
});

describe("STRONG signals on the chart", () => {
  it("each strategy has its own shape and sign", () => {
    const [s, c, sell] = strongMarkers(
      [sig({}), sig({ kind: "calm" }), sig({ side: "sell", call: "SELL" })], 60);
    expect(s).toMatchObject({ time: 3600, shape: "arrowUp", position: "belowBar", text: "⚡ STRONG BUY 87,500" });
    expect(c).toMatchObject({ shape: "square", text: "💎 CALM BUY 87,500" });
    expect(sell).toMatchObject({ shape: "arrowDown", position: "aboveBar", text: "⚡ STRONG SELL 87,500" });
  });

  it("a held one says WAIT and a finished one shows its exit", () => {
    const [w] = strongMarkers([sig({ status: "held", call: "WAIT" })], 60);
    expect(w).toMatchObject({ shape: "circle", text: "⚡ WAIT (buy held back)" });
    const [, out] = strongMarkers([sig({ status: "closed", exit: 89000, exit_time: 90100, r: 2.46 })], 60);
    expect(out).toMatchObject({ time: 90000, position: "aboveBar", shape: "circle", text: "⚡ EXIT 89,000 (+2.5R)" });
  });

  it("lines: entry, stop and where the stop follows; once it moved, the exit as it is now", () => {
    expect(strongLines(null)).toEqual([]);
    expect(strongLines(sig({})).map((l) => [l.price, l.title])).toEqual([
      [87500, "⚡ BUY entry"], [86900, "⚡ BUY stop"], [88900, "⚡ BUY stop follows from"],
    ]);
    expect(strongLines(sig({ kind: "calm", stop: 88000 })).map((l) => l.title)).toEqual([
      "💎 BUY entry", "💎 BUY exit now",
    ]);
  });

  it("one from before the first candle is not drawn on it", () => {
    const marks = strongMarkers([sig({ time: 100 }), sig({})], 60);
    expect(onChart(marks, 3600)).toEqual([marks[1]]);
    expect(onChart(marks, undefined)).toEqual([]);
  });

  it("keeps its words where other marks crowd it", () => {
    const [m] = strongMarkers([sig({})], 60);
    const other = { ...m!, text: "BUY 87,400" };
    expect(thinLabels([other, m!], 3600).map((x) => x.text)).toEqual(["", "⚡ STRONG BUY 87,500"]);
  });
});
