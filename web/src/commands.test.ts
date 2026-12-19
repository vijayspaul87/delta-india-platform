import { describe, expect, it } from "vitest";
import { applyOverlays, CHART_CMD_KEY, chartPath, parseCommand, takeChartCommand, timeframeOf } from "./commands";

describe("timeframeOf", () => {
  it("reads spoken and short timeframes", () => {
    expect(timeframeOf("btc 7 mins chart")).toBe("7m");
    expect(timeframeOf("seven minute chart")).toBe("7m");
    expect(timeframeOf("the 15m chart")).toBe("15m");
    expect(timeframeOf("1 hour chart")).toBe("1h");
    expect(timeframeOf("4h")).toBe("4h");
    expect(timeframeOf("daily chart")).toBe("1d");
  });
  it("ignores timeframes the chart does not have", () => {
    expect(timeframeOf("8 minute chart")).toBeNull();
    expect(timeframeOf("btc chart")).toBeNull();
  });
});

describe("parseCommand", () => {
  it("opens the owner's example: btc full 7 mins chart with trendlines", () => {
    const c = parseCommand("bring btc full 7 mins chart and plot trendlines");
    expect(c).toMatchObject({
      kind: "chart",
      symbol: "BTCUSD",
      res: "7m",
      full: true,
      draw: true, // "plot trendlines": Jarvis draws its own
      overlays: {},
    });
    expect(c?.say).toContain("BTC 7m chart full screen, drawing trendlines");
    expect(parseCommand("show btc chart with auto trend")).toMatchObject({ draw: false, overlays: { trend: true } });
    expect(parseCommand("draw trendlines on gold")).toMatchObject({ symbol: "XAUTUSD", draw: true });
  });
  it("reads gold, zones and hiding", () => {
    expect(parseCommand("Jarvis, show the gold 1 hour chart with zones")).toMatchObject({
      kind: "chart",
      symbol: "XAUTUSD",
      res: "1h",
      full: false,
      overlays: { zones: true },
    });
    expect(parseCommand("open btc chart without trendlines")).toMatchObject({
      overlays: { trend: false },
    });
    expect(parseCommand("plot trendlines")).toMatchObject({ kind: "chart", symbol: "BTCUSD", draw: true });
    expect(parseCommand("can you open the bitcoin chart full screen")).toMatchObject({ full: true });
  });
  it("opens pages", () => {
    expect(parseCommand("go to positions")).toEqual({ kind: "page", path: "/positions", say: "Opening positions" });
    expect(parseCommand("open news")).toMatchObject({ path: "/news" });
    expect(parseCommand("show order blocks")).toMatchObject({ kind: "chart", overlays: { ob: true } });
    expect(parseCommand("open multi chart")).toMatchObject({ kind: "page", path: "/multichart" });
  });
  it("leaves questions to Jarvis", () => {
    expect(parseCommand("Why no BTC trades today?")).toBeNull();
    expect(parseCommand("what is the btc trend on the 4h chart")).toBeNull();
    expect(parseCommand("btc chart looks weak")).toBeNull(); // no verb
    expect(parseCommand("show me the full history")).toMatchObject({ kind: "page", path: "/history" });
    expect(parseCommand("")).toBeNull();
  });
});

describe("chartPath / applyOverlays", () => {
  it("builds the trade or full-screen address", () => {
    expect(chartPath({ symbol: "BTCUSD", res: "7m", full: false })).toBe("/trade/BTCUSD?res=7m");
    expect(chartPath({ symbol: "XAUTUSD", res: null, full: true })).toBe("/chart/XAUTUSD");
  });
  it("sets the chart switches", () => {
    const set: Record<string, string> = {};
    applyOverlays({ trend: true, zones: false }, { setItem: (k, v) => void (set[k] = v) });
    expect(set).toEqual({ "ta.chart.trendlines": "1", "ta.chart.zones": "0" });
  });
});

describe("takeChartCommand", () => {
  const mem = (v: Record<string, string>) => ({
    getItem: (k: string) => v[k] ?? null,
    removeItem: (k: string) => void delete v[k],
  });
  it("hands the command to a chart of that symbol once, while fresh", () => {
    const v = { [CHART_CMD_KEY]: JSON.stringify({ symbol: "BTCUSD", res: "7m", overlays: {}, draw: true, at: 1000 }) };
    expect(takeChartCommand("XAUTUSD", 2000, mem(v))).toBeNull(); // another symbol: left waiting
    expect(takeChartCommand("BTCUSD", 2000, mem(v))).toMatchObject({ res: "7m", draw: true });
    expect(takeChartCommand("BTCUSD", 2000, mem(v))).toBeNull(); // used up
    const old = { [CHART_CMD_KEY]: JSON.stringify({ symbol: "BTCUSD", res: null, overlays: {}, draw: false, at: 0 }) };
    expect(takeChartCommand("BTCUSD", 60_000, mem(old))).toBeNull();
    expect(old[CHART_CMD_KEY]).toBeUndefined(); // stale: dropped
  });
});
