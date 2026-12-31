// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import {
  guessCommand,
  yesNo,
  commandFrom, applyOverlays, CHART_CMD_KEY, chartPath, parseCommand, sayIn, takeChartCommand, timeframeOf } from "./commands";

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
    expect(parseCommand("open the weekly review")).toMatchObject({ path: "/review" });
    expect(parseCommand("open news")).toMatchObject({ path: "/news" });
    expect(parseCommand("show order blocks")).toMatchObject({ kind: "chart", overlays: { ob: true } });
    // smart money layer
    expect(parseCommand("show smart money on the gold 15 minute chart")).toMatchObject({ kind: "chart", symbol: "XAUTUSD", res: "15m", overlays: { smc: true } });
    expect(parseCommand("show reversal patterns on the gold 1 hour chart")).toMatchObject({ symbol: "XAUTUSD", res: "1h", overlays: { patterns: true } });
    expect(parseCommand("show macd on the gold 1 hour chart")).toMatchObject({ symbol: "XAUTUSD", res: "1h", overlays: { macd: true } });
    expect(parseCommand("what does the macd say on btc?")).toBeNull();
    expect(parseCommand("hide the trade box on the btc chart")).toMatchObject({ symbol: "BTCUSD", overlays: { box: false } });
    expect(parseCommand("hide macd on gold")).toMatchObject({ symbol: "XAUTUSD", overlays: { macd: false } });
    expect(parseCommand("show the trade box on gold")).toMatchObject({ overlays: { box: true } });
    expect(parseCommand("hide the positions page")).toBeNull();
    expect(parseCommand("open btc chart without patterns")).toMatchObject({ overlays: { patterns: false } });
    expect(parseCommand("open btc chart with strong signals")).toMatchObject({ overlays: { strong: true } });
    expect(parseCommand("show fvg on btc chart")).toMatchObject({ overlays: { smc: true } });
    expect(parseCommand("open btc chart without smc")).toMatchObject({ overlays: { smc: false } });
    expect(sayIn(parseCommand("show smart money on btc chart")!)).toContain("with smart money");
    expect(parseCommand("show my boss the btc chart")).not.toMatchObject({ overlays: { smc: true } });
    // big orders layer: walls and big trades
    expect(parseCommand("show big orders on the btc chart")).toMatchObject({ kind: "chart", overlays: { big: true } });
    expect(parseCommand("show whales on gold chart")).toMatchObject({ symbol: "XAUTUSD", overlays: { big: true } });
    expect(parseCommand("show buy walls on btc chart")).toMatchObject({ overlays: { big: true } });
    expect(sayIn(parseCommand("show big orders on btc chart")!)).toContain("with big orders");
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

describe("wider wording", () => {
  it("takes Hinglish, synonyms and phrases with no verb", () => {
    expect(parseCommand("BTC ka 7 minute chart dikhao")).toMatchObject({ kind: "chart", symbol: "BTCUSD", res: "7m" });
    expect(parseCommand("gold 1 hour chart")).toMatchObject({ symbol: "XAUTUSD", res: "1h" });
    expect(parseCommand("gold 1hr")).toMatchObject({ symbol: "XAUTUSD", res: "1h" });
    expect(parseCommand("btc 15 mins")).toMatchObject({ res: "15m" });
    expect(parseCommand("btc daily chart")).toMatchObject({ res: "1d" });
    expect(parseCommand("trendlines on gold")).toMatchObject({ symbol: "XAUTUSD", overlays: { trend: true } });
    expect(parseCommand("gold par trendline lagao")).toMatchObject({ symbol: "XAUTUSD", draw: true });
    expect(parseCommand("positions page")).toMatchObject({ kind: "page", path: "/positions" });
    expect(parseCommand("orders kholo")).toMatchObject({ kind: "page", path: "/orders" });
    expect(parseCommand("take me to my trades")).toMatchObject({ kind: "page", path: "/history" });
    expect(parseCommand("pull up the P&L page")).toMatchObject({ kind: "page", path: "/history" });
    expect(parseCommand("can I see the gold chart")).toMatchObject({ kind: "chart", symbol: "XAUTUSD" });
    expect(parseCommand("open the bots")).toMatchObject({ kind: "page", path: "/bot" });
    expect(parseCommand("show sup res zones on btc")).toMatchObject({ overlays: { zones: true } });
  });
  it("still leaves facts and remarks to Jarvis", () => {
    expect(parseCommand("my positions")).toBeNull();
    expect(parseCommand("btc price")).toBeNull();
    expect(parseCommand("gold trend")).toBeNull();
    expect(parseCommand("btc chart looks weak today")).toBeNull();
    expect(parseCommand("what is my pnl")).toBeNull();
  });
});

describe("guessCommand / yesNo / commandFrom", () => {
  it("guesses a screen for near misses, never for a clear command or plain question", () => {
    expect(guessCommand("is the gold 15 chart there")).toMatchObject({ kind: "chart", symbol: "XAUTUSD", res: "15m" });
    expect(guessCommand("positions?")).toBeNull(); // a fact: quick answer
    expect(guessCommand("where are my positions page")).toMatchObject({ kind: "page", path: "/positions" });
    expect(guessCommand("open btc chart")).toBeNull(); // clear: parseCommand runs it
    expect(guessCommand("why did btc fall")).toBeNull();
    expect(guessCommand("what's the btc trend")).toBeNull(); // a free quick answer
    expect(guessCommand("what does the gold chart say")).toBeNull();
    expect(guessCommand("gold trend")).toBeNull();
  });
  it("reads yes and no", () => {
    expect(yesNo("Yes please")).toBe("yes");
    expect(yesNo("haan")).toBe("yes");
    expect(yesNo("no, ask jarvis")).toBe("no");
    expect(yesNo("nahi")).toBe("no");
    expect(yesNo("maybe later")).toBeNull();
  });
  it("builds a command from the fallback reader's fields", () => {
    expect(commandFrom({ kind: "page", path: "/orders" })).toMatchObject({ kind: "page", path: "/orders" });
    expect(commandFrom({ kind: "page", path: "/evil" })).toBeNull();
    expect(commandFrom({ kind: "chart", symbol: "XAUTUSD", res: "4h", draw: true })).toMatchObject({
      symbol: "XAUTUSD",
      res: "4h",
      draw: true,
    });
    expect(commandFrom({ kind: "chart", symbol: "ETHUSD", res: "9m" })).toMatchObject({ symbol: "BTCUSD", res: null });
  });
});

describe("one signal", () => {
  const one = (t: string) => {
    const c = parseCommand(t);
    return c?.kind === "chart" ? c.overlays.one : undefined;
  };
  it("asks for the clean chart, or for all the layers", () => {
    for (const t of ["show only one signal", "hide the noise", "open the clean chart", "hide all the arrows"])
      expect(one(t), t).toBe(true);
    for (const t of ["show everything", "show all my layers", "hide one signal"]) expect(one(t), t).toBe(false);
    expect(one("open btc chart with zones")).toBeUndefined();
    expect(parseCommand("is there one signal today?")).toBeNull();
  });
  it("switches the layers off and back on", () => {
    localStorage.clear();
    localStorage.setItem("ta.chart.smc", "1");
    applyOverlays({ one: true });
    expect(localStorage.getItem("ta.chart.smc")).toBe("0");
    applyOverlays({ one: false });
    expect(localStorage.getItem("ta.chart.smc")).toBe("1");
  });
});
