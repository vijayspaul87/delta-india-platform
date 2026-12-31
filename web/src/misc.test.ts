// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { pct, ratioText, lotsFor, refusal, usdFor } from "./components/BracketPresets";
import { countdown, eventNewsLink, eventWords, ffDayLink, matchNews, newsPath, safeLink } from "./components/MarketNews";
import { toUrgent } from "./components/UrgentPopups";
import { curvePoints, r as rText } from "./components/BotAnalysis";
import { leader } from "./components/BotLeaderboard";
import { COMMANDS, filterCommands } from "./pages/Commands";
import { obLines, obMarkers, shortWhy } from "./obSignals";
import { crosshairLabel, tickLabel } from "./axisTime";
import { TickMarkType, type UTCTimestamp } from "lightweight-charts";
import { defaultPanels } from "./pages/MultiChart";
import { sheetCalc } from "./pages/QuickTrade";
import { bytes, upFor } from "./pages/Server";
import { heartbeatAge, paramErrors, runnerMode, winRate } from "./pages/Bot";
import { fixesFor, leverageChoices, maxAllowedSize } from "./components/RiskFixes";
import { shouldLock } from "./lock";
import { includedCommits } from "./pages/Deployments";
import { bounds } from "./pages/History";
import { diffLimits } from "./pages/Risk";
import { match } from "./router";
import { chartTabUrl, fillMarkers, mergeBars, recentBars } from "./pages/Charts";
import type { Candle } from "./api";
import type { Fill } from "./api";
import { signedUsd } from "./format";

describe("router.match", () => {
  it("matches params and optional params", () => {
    expect(match("/trade/:symbol?", "/trade")).toEqual({});
    expect(match("/trade/:symbol?", "/trade/BTCUSD")).toEqual({
      symbol: "BTCUSD",
    });
    expect(match("/history/:tab?", "/history/fills")).toEqual({ tab: "fills" });
    expect(match("/trade/:symbol?", "/orders")).toBeNull();
    expect(match("/trade/:symbol?", "/trade/a/b")).toBeNull();
  });
});

describe("idle lock", () => {
  it("locks after the idle time", () => {
    expect(shouldLock(0, 14 * 60_000, 15)).toBe(false);
    expect(shouldLock(0, 15 * 60_000, 15)).toBe(true);
  });
});

describe("history date bounds", () => {
  it("to is inclusive of the whole day", () => {
    const b = bounds({ from: "2026-12-01", to: "2026-12-01" });
    expect(new Date(b.until!).getTime() - new Date(b.since!).getTime()).toBe(
      86_400_000,
    );
    expect(bounds({ from: "", to: "" })).toEqual({
      since: undefined,
      until: undefined,
    });
  });
});

describe("risk limit diff", () => {
  const orig = {
    max_order_size: 500,
    pnl_asset: "USD",
    correlation_groups: { g: { symbols: ["A"] } },
  };
  it("sends only changed fields with the right types", () => {
    const form = {
      max_order_size: "400",
      pnl_asset: "USD",
      correlation_groups: '{"g":{"symbols":["A"]}}',
    };
    expect(diffLimits(orig, form)).toEqual({
      changes: { max_order_size: 400 },
      errors: [],
    });
  });
  it("rejects bad numbers and JSON", () => {
    const r = diffLimits(orig, {
      max_order_size: "abc",
      pnl_asset: "USD",
      correlation_groups: "{",
    });
    expect(r.errors).toHaveLength(2);
  });
});

describe("chart markers", () => {
  it("puts fills on their bar, buys below and sells above", () => {
    const f = (ts: string, side: "buy" | "sell") =>
      ({ ts, side, size: "2", price: "100" }) as unknown as Fill;
    const m = fillMarkers(
      [f("2026-12-01T00:01:30Z", "sell"), f("2026-12-01T00:00:10Z", "buy")],
      1,
    );
    expect(m.map((x) => [x.time, x.position, x.shape])).toEqual([
      [Date.UTC(2026, 11, 1, 0, 0) / 1000, "belowBar", "arrowUp"],
      [Date.UTC(2026, 11, 1, 0, 1) / 1000, "aboveBar", "arrowDown"],
    ]);
    // 7m bars restart at midnight UTC
    const late = fillMarkers([f("2026-12-01T23:59:00Z", "buy")], 7);
    expect(late[0]!.time).toBe(Date.UTC(2026, 11, 1, 23, 55) / 1000);
  });

  it("groups fills on the same bar and side into one marker with the average price", () => {
    const f = (ts: string, side: "buy" | "sell", size: string, price: string) =>
      ({ ts, side, size, price }) as unknown as Fill;
    const m = fillMarkers(
      [
        f("2026-12-01T00:00:10Z", "buy", "1", "100"),
        f("2026-12-01T00:02:00Z", "buy", "1", "102"),
        f("2026-12-01T00:03:00Z", "buy", "2", "103"),
        f("2026-12-01T00:04:00Z", "sell", "4", "104"),
      ],
      7,
    );
    expect(m.map((x) => x.text)).toEqual(["B 4@102 (3 fills)", "S 4@104"]);
  });

  it("merges live bars: replace the same bar, append newer, ignore unknown older", () => {
    const c = (time: number, close: string) =>
      ({ time, open: "1", high: "2", low: "0", close, volume: "1" }) as Candle;
    const base = [c(60, "1"), c(120, "2")];
    expect(mergeBars(base, [c(120, "3")]).map((b) => b.close)).toEqual([
      "1",
      "3",
    ]);
    expect(mergeBars(base, [c(180, "4")]).map((b) => b.time)).toEqual([
      60, 120, 180,
    ]);
    expect(mergeBars(base, [c(0, "9")])).toBe(base);
    expect(
      mergeBars(base, [c(60, "5"), c(120, "6")]).map((b) => b.close),
    ).toEqual(["5", "6"]);
  });
});

describe("countdown", () => {
  it("formats hours and minutes until a time", async () => {
    const { countdown } = await import("./pages/Trade");
    const now = Date.parse("2026-12-12T10:00:00Z");
    expect(countdown("2026-12-12T13:17:30Z", now)).toBe("03h:17m");
    expect(countdown("2026-12-12T09:00:00Z", now)).toBe("now");
  });
});

describe("journal summary", () => {
  it("counts closed trades, win rate, net and average R", async () => {
    const { summarize } = await import("./pages/Journal");
    const base = { status: "closed", r_multiple: null } as const;
    const s = summarize([
      { ...base, net: "10", r_multiple: "1" },
      { ...base, net: "-4", r_multiple: "-0.5" },
      { ...base, net: "2" },
      { status: "open", net: null, r_multiple: null },
    ] as never);
    expect(s.closed).toBe(3);
    expect(s.open).toBe(1);
    expect(s.winRate).toBeCloseTo(66.67, 1);
    expect(s.net).toBe(8);
    expect(s.avgR).toBeCloseTo(0.25);
  });
});

describe("risk limits form", () => {
  it("sends booleans as changes", () => {
    const { changes } = diffLimits(
      { require_stop_loss: false, max_order_size: 5 },
      { require_stop_loss: "true", max_order_size: "5" },
    );
    expect(changes).toEqual({ require_stop_loss: "true" });
  });
});

describe("risk:reward boxes", () => {
  it("turns risk:reward into reward per 1 risk", async () => {
    const { parseRatio, sltpExample } = await import("./pages/Risk");
    expect(parseRatio("1", "2")).toBe("2");
    expect(parseRatio("2", "10")).toBe("5");
    expect(parseRatio("0", "2")).toBeNull();
    expect(sltpExample("0.25", "2")).toContain("take-profit 50,250 (+0.5%)");
    expect(sltpExample("0.6", "2")).toContain("too wide for 100x");
  });
});

describe("includedCommits", () => {
  const c = (sha: string) => ({ sha, subject: sha, author: "", date: "" });
  it("returns the target and everything older (pending is newest first)", () => {
    const pending = [c("c3"), c("c2"), c("c1")];
    expect(includedCommits(pending, "c2").map((x) => x.sha)).toEqual(["c2", "c1"]);
    expect(includedCommits(pending, "c3")).toHaveLength(3);
    expect(includedCommits(pending, "zz")).toEqual([]);
  });
});

describe("market news", () => {
  it("builds the query and renders only http(s) links", () => {
    expect(newsPath("all", false)).toBe("/news?hours=24&limit=50");
    expect(newsPath("crypto", true)).toBe("/news?hours=24&limit=50&topic=crypto&major_only=true");
    expect(newsPath("all", false, true)).toBe("/news?hours=24&limit=5&critical_only=true");
    expect(safeLink("https://x.test/a")).toBe("https://x.test/a");
    expect(safeLink("javascript:alert(1)")).toBeUndefined();
  });
});

describe("bracket presets", () => {
  it("shows the ratio of the points", () => {
    expect(ratioText("100", "300")).toBe("1 : 3");
    expect(ratioText("100", "500")).toBe("1 : 5");
    expect(ratioText("8", "20")).toBe("1 : 2.5");
    expect(ratioText("", "300")).toBe("");
  });
});

describe("point value", () => {
  it("BTC: 1000 lots x 100 points = $100; ETH: 100 lots x 100 points = $100", () => {
    expect(usdFor(100, 1000, 0.001)).toBeCloseTo(100);
    expect(usdFor(100, 100, 0.01)).toBeCloseTo(100);
    expect(pct("0.0005")).toBe("0.05 %");
    expect(pct(null)).toBe("—");
  });
});

describe("urgent pop-ups", () => {
  const ev = (kind: string, data: Record<string, unknown>) => ({ stream: "alerts", kind, data }) as never;
  it("pops critical alerts and critical news only", () => {
    expect(toUrgent(ev("kill.manual", { severity: "critical", title: "KILL", reason: "x" }))?.title).toBe("KILL");
    expect(toUrgent(ev("fill", { severity: "info" }))).toBeNull();
    expect(toUrgent(ev("news.major", { severity: "important", title: "Crypto: Fed cuts" }))).toBeNull();
    const n = toUrgent(ev("news.major", { severity: "important", critical: true, title: "Crypto: Fed cuts", link: "https://x.test/a" }));
    expect(n?.title).toBe("News: Fed cuts");
    expect(n?.link).toBe("https://x.test/a");
    expect(toUrgent(ev("news.major", { critical: true, title: "t", link: "javascript:x" }))?.link).toBeUndefined();
  });
  it("pop-up level: critical only, important (default in the app), every alert", () => {
    const imp = ev("bot.open", { severity: "important", title: "PAPER SHORT 1000 BTCUSD" });
    const info = ev("setup", { severity: "info", title: "SETUP short BTCUSD" });
    expect(toUrgent(imp, 0, "critical")).toBeNull();
    expect(toUrgent(imp, 0, "important")?.title).toBe("PAPER SHORT 1000 BTCUSD");
    expect(toUrgent(info, 0, "important")).toBeNull();
    expect(toUrgent(info, 0, "all")?.title).toBe("SETUP short BTCUSD");
    expect(toUrgent(ev("kill.manual", { severity: "critical", title: "KILL" }), 0, "critical")?.critical).toBe(true);
  });
  it("STRONG and PROBABLE only: weaker ideas and WAITs do not interrupt, everything else does", () => {
    const pop = (kind: string, d: Record<string, unknown>, only = true) => toUrgent(ev(kind, { title: "t", ...d }), 0, "all", only);
    expect(pop("signal.strong", { verdict: { call: "BUY" } })?.title).toBe("t");
    expect(toUrgent(ev("signal.strong", { title: "t", verdict: { call: "BUY" } }), 0, "critical", true)?.title).toBe("t");
    expect(pop("signal.strong", { verdict: { call: "WAIT" } })).toBeNull();
    expect(pop("signal.again", { verdict: { call: "BUY" } })?.title).toBe("t");
    expect(pop("signal.again", { verdict: { call: "BUY" }, in_trade: "you have a live BUY open" })).toBeNull();
    expect(pop("signal.confluence", { strong: true, verdict: { call: "SELL" } })?.title).toBe("t");
    expect(pop("signal.confluence", { strong: true, verdict: { call: "WAIT" } })).toBeNull();
    for (const k of ["setup", "signal.ob", "signal.confluence", "signal.claude", "signal.result"]) {
      expect(pop(k, {})).toBeNull();
      expect(pop(k, {}, false)?.title).toBe("t");
    }
    expect(pop("kill.auto", { severity: "critical" })?.critical).toBe(true);
    expect(pop("bot.close", {})?.title).toBe("t");
  });
  it("pops economic calendar and BTC move alerts", () => {
    const c = toUrgent(ev("econ.event", { severity: "important", title: "US CPI m/m in 5 min", events: "CPI m/m: forecast 0.3%", note: "Spreads widen." }));
    expect(c?.title).toBe("US CPI m/m in 5 min");
    expect(c?.body).toBe("CPI m/m: forecast 0.3% Spreads widen.");
    expect(toUrgent(ev("btc.move", { severity: "important", title: "BTC down -1.20% in 15 min", from: "100", price: "98.8" }))?.body).toBe("From 100 to 98.8");
  });
  it("calendar details link: the US day on ForexFactory", () => {
    expect(ffDayLink("2026-12-15T13:30:00Z")).toBe("https://www.forexfactory.com/calendar?day=dec15.2026");
    expect(ffDayLink("2026-12-16T02:00:00Z")).toBe("https://www.forexfactory.com/calendar?day=dec15.2026"); // 21:00 in New York
  });
  it("event news link and headline search", () => {
    expect(eventWords("Core PPI m/m")).toBe("Core PPI");
    expect(eventNewsLink("Core PPI m/m")).toContain("q=US%20Core%20PPI%20when%3A2d");
    const n = (title: string) => ({ title, summary: "" }) as never;
    expect(matchNews([n("US PPI rises 0.3%"), n("Bitcoin slips")], "ppi").length).toBe(1);
    expect(matchNews([n("a"), n("b")], "").length).toBe(2);
  });
  it("calendar countdown", () => {
    const now = Date.parse("2026-12-15T12:00:00Z");
    expect(countdown("2026-12-15T13:30:00Z", now)).toBe("in 1h 30m");
    expect(countdown("2026-12-15T12:04:00Z", now)).toBe("in 4m");
    expect(countdown("2026-12-17T13:00:00Z", now)).toBe("in 2d 1h");
    expect(countdown("2026-12-15T11:50:00Z", now)).toBe("released 10m ago");
  });
});

describe("quick trade sheet maths", () => {
  it("BTC: 1000 lots, SL 100 / TP 300 points -> -$100 / +$300; fees cut the R:R", () => {
    const c = sheetCalc("buy", 100_000, 1000, 100, 300, 0.001, 0.0002, 0.0005, false);
    expect(c.sl).toBe(99_900);
    expect(c.tp).toBe(100_300);
    expect(c.riskUsd).toBeCloseTo(100);
    expect(c.rewardUsd).toBeCloseTo(300);
    expect(c.perPointUsd).toBeCloseTo(1);
    expect(c.rrAfterFees).toBeLessThan(3);
    expect(c.rrAfterFees).toBeGreaterThan(1);
  });
  it("short mirrors; ETH 100 lots x 10 points = $10", () => {
    const c = sheetCalc("sell", 3_500, 100, 10, 20, 0.01, 0.0002, 0.0005, true);
    expect(c.sl).toBe(3_510);
    expect(c.tp).toBe(3_480);
    expect(c.riskUsd).toBeCloseTo(10);
  });
});

describe("risk fixes", () => {
  const pv = (checks: { check: string; ok: boolean; detail?: string }[]) =>
    ({ leverage: "100", max_leverage: "10", risk: { approved: false, reason: "x", checks } }) as never;
  it("explains a failed check and offers the fix", () => {
    const quote = { leverage: "100", risk_max_leverage: "10" } as never;
    const [f] = fixesFor(pv([{ check: "max_leverage", ok: false, detail: "100 > 10" }, { check: "kill_switch", ok: true }]), quote);
    expect(f?.title).toContain("100x is above your limit of 10x");
    expect(f?.leverage).toBe(10);
    expect(f?.riskPage).toBe(true);
    const [g] = fixesFor(pv([{ check: "max_order_notional", ok: false, detail: "3000 > 2500" }]));
    expect(g?.title).toContain("Too large");
    expect(g?.leverage).toBeUndefined();
  });
  it("leverage choices stay within Delta's and your limit", () => {
    expect(leverageChoices(100, 10)).toEqual([1, 2, 3, 5, 10]);
    expect(leverageChoices(200, null).at(-1)).toBe(200);
  });
});

describe("largest allowed size", () => {
  it("takes the tightest of the size and value limits", () => {
    const p = {
      risk: {
        approved: false,
        reason: "x",
        checks: [
          { check: "max_order_size", ok: false, detail: "1000 > 50" },
          { check: "max_order_notional", ok: false, detail: "49825.80 > 2500" },
          { check: "kill_switch", ok: true, detail: "" },
        ],
      },
    } as never;
    expect(maxAllowedSize(p, 1000)).toBe(50); // 2500 / 49.83 per lot = 50
    const q = { risk: { approved: false, reason: "x", checks: [{ check: "max_order_notional", ok: false, detail: "49825.80 > 2500" }] } } as never;
    expect(maxAllowedSize(q, 1000)).toBe(50);
    const k = { risk: { approved: false, reason: "x", checks: [{ check: "kill_switch", ok: false, detail: "active" }] } } as never;
    expect(maxAllowedSize(k, 10)).toBeNull();
  });
});

describe("bot", () => {
  it("win rate", () => {
    expect(winRate({ closed: 0, wins: 0 })).toBe("—");
    expect(winRate({ closed: 3, wins: 2 })).toBe("67%");
  });
});

describe("bot strategy settings", () => {
  const ok = { trend_tfs: ["1h", "4h"], direction: "both", filter_ema: 20, entry_ema: 20, zone_atr: 0.5,
    touch_bars: 5, trigger_minutes: 7, min_rr_after_fees: 1, valid_min: 15, symbols: [] } as const;
  it("checks the ranges like the server", () => {
    expect(paramErrors({ ...ok, trend_tfs: [...ok.trend_tfs], symbols: [] })).toEqual([]);
    expect(paramErrors({ ...ok, trend_tfs: [], symbols: [] })).toContain("Pick at least one trend timeframe");
    expect(paramErrors({ ...ok, trend_tfs: ["1h"], symbols: [], zone_atr: 9 })[0]).toContain("Pullback zone depth");
  });
});

describe("strategy library modes", () => {
  it("maps a runner strategy's state to Off / Paper / Live", () => {
    expect(runnerMode({ state: "backtested", paused: false })).toBe("off");
    expect(runnerMode({ state: "paper", paused: false })).toBe("paper");
    expect(runnerMode({ state: "live_small", paused: false })).toBe("live");
    expect(runnerMode({ state: "live", paused: true })).toBe("off");
  });
});

describe("bot engine heartbeat", () => {
  it("is the age of the last heartbeat, or null when the agent is not reporting", () => {
    expect(heartbeatAge({ ts: 1000 }, 1012)).toBe(12);
    expect(heartbeatAge(null, 1012)).toBeNull();
    expect(heartbeatAge({}, 1012)).toBeNull();
  });
});

describe("server page", () => {
  it("formats sizes", () => {
    expect(bytes(512)).toBe("512 B");
    expect(bytes(1536)).toBe("1.5 KB");
    expect(bytes(3.2 * 1024 ** 3)).toBe("3.2 GB");
  });
});

describe("bot analysis", () => {
  it("formats R and draws the curve with a zero line", () => {
    expect(rText(1.234)).toBe("+1.23R");
    expect(rText(-0.5)).toBe("−0.50R");
    expect(rText(null)).toBe("—");
    const c = curvePoints([["a", 2], ["b", -2]], 100, 40);
    expect(c.points).toBe("0,20 50,0 100,40");
    expect(c.zeroY).toBe(20);
  });
});

describe("bot leaderboard", () => {
  it("names a leader only when someone is up", () => {
    const row = (strategy: string, live_r: number) => ({ strategy, live_r }) as never;
    expect(leader([row("a", 1.5), row("b", 0.2)])?.strategy).toBe("a");
    expect(leader([row("a", -0.5)])).toBeNull();
    expect(leader([])).toBeNull();
  });
});

describe("slash commands page", () => {
  it("lists every top-level command and filters by text", () => {
    const all = COMMANDS.flatMap((g) => g.items.map((c) => c.cmd.split(" ")[0]));
    for (const c of ["/trend", "/entry", "/close", "/deploy", "/bot", "/ask"]) expect(all).toContain(c);
    const r = filterCommands("report");
    expect(r.flatMap((g) => g.items.map((c) => c.cmd))).toEqual(["/bot report", "/bot report week", "/bot report month", "/bot week"]);
    expect(filterCommands("zzz")).toEqual([]);
  });
});

describe("OB ideas on the chart", () => {
  const sig = { time: 1000 * 420, close_time: 1001 * 420, side: "sell" as const, entry: 45100, stop: 45500, risk_points: 400, target_2r: 44300, target_4r: 43500, trend: "down" };
  it("puts markers on the chart's own bars", () => {
    const [m] = obMarkers([sig], 15);
    expect(m!.time).toBe(Math.floor((1000 * 420) / 900) * 900);
    expect(m!.text).toBe("SELL 45,100");
    expect(m!.position).toBe("aboveBar");
  });
  it("draws the value area and a fresh idea's levels", () => {
    const d = { minutes: 7, trend: "down" as const, value_area: { val: 44000, vah: 46000, poc: 45000 }, signals: [sig], last_bar: null };
    const now = sig.close_time + 600;
    expect(obLines(d, true, true, now).map((l) => l.price)).toEqual([46000, 45000, 44000, 45100, 45500, 44300, 43500]);
    expect(obLines(d, false, true, now + 7 * 3600)).toEqual([]); // the idea is stale after 6 h
    expect(obLines(undefined, true, true, now)).toEqual([]);
  });
  it("shows near misses (value-area filter) grey, without levels", () => {
    const near = { ...sig, status: "filtered" as const, why: "entry outside the 3-day value area" };
    const [m] = obMarkers([near], 7);
    expect(m!.text).toBe("SELL? 45,100 · outside value area");
    expect(m!.shape).toBe("circle");
    const d = { minutes: 7, trend: "down" as const, value_area: null, signals: [near], last_bar: null };
    expect(obLines(d, false, true, near.close_time + 60)).toEqual([]);
  });
  it("a FRVP POC retest is an amber POC BUY / SELL with its levels", () => {
    const fr = { ...sig, status: "frvp" as const, level: 45300 };
    const [m] = obMarkers([fr], 7);
    expect(m!.text).toBe("POC SELL 45,100");
    expect(m!.color).toBe("#d97706");
    const d = { minutes: 7, trend: "down" as const, value_area: null, signals: [fr], last_bar: null };
    expect(obLines(d, true, true, fr.close_time + 60).map((l) => l.price)).toContain(45500);
  });
  it("a retest is a bold BUY / SELL with its levels", () => {
    const rt = { ...sig, status: "retest" as const, why: "held" };
    const [m] = obMarkers([rt], 7);
    expect(m!.text).toBe("RETEST SELL 45,100");
    expect(m!.size).toBe(2);
    const d = { minutes: 7, trend: "down" as const, value_area: null, signals: [rt], last_bar: null };
    expect(obLines(d, false, true, rt.close_time + 60)[0]!.title).toBe("RETEST SELL idea entry");
  });
  it("a confluence idea: a star marker with its score, and its levels", () => {
    const cf = { ...sig, status: "confluence" as const, score: 7, max: 8 };
    expect(obMarkers([cf], 30)[0]!.text).toBe("★ SELL 45,100 (7/8)");
    const d = { minutes: 7, trend: "down" as const, value_area: null, signals: [cf], last_bar: null };
    expect(obLines(d, false, true, cf.close_time + 60)[0]!.price).toBe(45100);
  });
  it("marks a possible trend reversal blue, without levels", () => {
    const rev = { ...sig, side: "buy" as const, status: "reversal" as const, why: "x" };
    const [m] = obMarkers([rev], 30);
    expect(m!.text).toBe("REVERSAL ↑ BUY? 45,100");
    expect(m!.color).toBe("#2563eb");
    const d = { minutes: 7, trend: "down" as const, value_area: null, signals: [rev], last_bar: null };
    expect(obLines(d, false, true, rev.close_time + 60)).toEqual([]);
  });
  it("names the first reason a zone rejection was skipped", () => {
    const counter = { ...sig, side: "buy" as const, status: "filtered" as const, why: "against the 4h trend, weak close (not in the candle's last 40 %)" };
    expect(obMarkers([counter], 7)[0]!.text).toBe("BUY? 45,100 · against 4h trend");
    expect(shortWhy(null)).toBe("skipped");
  });
});

describe("chart tab and multi-chart", () => {
  it("opens the chart in its own tab with the timeframe", () => {
    expect(chartTabUrl("BTCUSD", "7m")).toBe("/app/chart/BTCUSD?res=7m");
  });
  it("starts the panels on the strategies' timeframes", () => {
    const p = defaultPanels(["BTCUSD", "ETHUSD"], ["1m", "7m", "15m", "30m", "1h"]);
    expect(p.map((x) => x.res)).toEqual(["7m", "30m", "1h", "15m"]);
    expect(p.every((x) => x.symbol === "BTCUSD")).toBe(true);
  });
});

describe("readable starting zoom", () => {
  it("about 7 px a candle: fewer on a phone, 150 at most", () => {
    expect(recentBars(390)).toBe(56);
    expect(recentBars(1400)).toBe(150);
    expect(recentBars(200)).toBe(40);
    expect(recentBars(0)).toBe(150); // not laid out yet
  });
});

describe("chart time axis (local time, like Delta)", () => {
  const t = (Date.UTC(2026, 11, 15, 9, 5) / 1000) as UTCTimestamp;
  it("labels hours, days, months and years in IST", () => {
    expect(tickLabel(t, TickMarkType.Time, "Asia/Kolkata")).toBe("14:35");
    expect(tickLabel(t, TickMarkType.DayOfMonth, "Asia/Kolkata")).toBe("15 Dec");
    expect(tickLabel(t, TickMarkType.Month, "Asia/Kolkata")).toBe("Dec");
    expect(tickLabel(t, TickMarkType.Year, "Asia/Kolkata")).toBe("2026");
  });
  it("shows the full date and time on the crosshair", () => {
    expect(crosshairLabel(t, "Asia/Kolkata")).toBe("Tue 15 Dec '26 14:35");
  });
});

describe("server up-time", () => {
  it("shows hours under a day, days after", () => {
    expect(upFor(null)).toBe("—");
    expect(upFor(0)).toBe("under an hour");
    expect(upFor(0.1)).toBe("2 h");
    expect(upFor(3.2)).toBe("3.2 days");
  });
});

describe("signed dollars", () => {
  it("one style for every money cell", () => {
    expect(signedUsd("4.4")).toBe("+$4.40");
    expect(signedUsd(0)).toBe("$0.00");
    expect(signedUsd(-1234.5)).toBe("\u2212$1,234.50");
    expect(signedUsd(null)).toBe("—");
    expect(signedUsd(undefined)).toBe("—");
  });
});

describe("lots for a dollar", () => {
  it("depends on the move, and rounds up", () => {
    expect(lotsFor(1, 1, 0.001)).toBe(1000);
    expect(lotsFor(1, 0.01, 0.001)).toBe(100000);
    expect(lotsFor(5, 7, 0.001)).toBe(715);
    expect(refusal("max_order_size: 1000 > 500; max_order_notional: 9 > 5")).toBe("max order size: 1000 > 500 (and 1 more).");
    expect(lotsFor(1, 0, 0.001)).toBeNull();
    expect(lotsFor(Number.NaN, 1, 0.001)).toBeNull();
  });
});
