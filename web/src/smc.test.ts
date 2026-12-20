import { describe, expect, it } from "vitest";
import {
  SMC_GUIDE,
  smcLines,
  smcMarkers,
  smcMinutes,
  smcRecordLine,
  smcWhy,
  type SmcData,
} from "./smc";

const sig = {
  time: 9000,
  close_time: 9900,
  side: "buy" as const,
  entry: 103.2,
  stop: 99.6,
  risk_points: 3.6,
  target_2r: 110.4,
  target_4r: 117.6,
  trend: "up",
  status: "idea" as const,
  score: 2,
  max: 3,
  why: "structure up, back into a fair value gap, after a sweep of the lows",
  zone: { top: 101.5, btm: 100, since: 8100 },
};
const d: SmcData = {
  symbol: "BTCUSD",
  minutes: 15,
  trend: "up",
  events: [{ time: 7200, kind: "CHoCH", side: "up", level: 104.5, from: 5400 }],
  gaps: [
    { side: "down", top: 106.8, btm: 105.4, since: 8000 },
    { side: "up", top: 101.5, btm: 100, since: 8100 },
  ],
  sweeps: [{ time: 3600, side: "up", level: 98.4 }],
  signals: [sig],
  range: { high: 108.5, low: 97, eq: 102.75, zone: "premium" },
  last_bar: 9900,
  price: 104.9,
};

describe("SMC layer on the chart", () => {
  it("marks breaks, sweeps and signals on the chart's own bars", () => {
    const m = smcMarkers(d, 15);
    expect(m.map((x) => x.text)).toEqual([
      "CHoCH ↑",
      "$ lows swept",
      "SMC BUY 103.2 (2/3)",
    ]);
    expect(m[2]).toMatchObject({
      position: "belowBar",
      shape: "arrowUp",
      time: 9000,
    });
    // on a 1h chart a 15m time floors to the hour
    expect(smcMarkers(d, 60)[2]!.time).toBe(7200);
    expect(smcMarkers(undefined, 15)).toEqual([]);
  });

  it("draws the gaps near price, the range middle and a fresh signal's levels", () => {
    const l = smcLines(d, 9900 + 600);
    expect(l.map((x) => x.title)).toEqual([
      "bearish FVG top",
      "bearish FVG bottom",
      "bullish FVG top",
      "bullish FVG bottom",
      "SMC range middle (premium / discount)",
      "SMC BUY entry",
      "SMC stop (1R)",
      "SMC target 2R",
    ]);
    expect(l.find((x) => x.title === "SMC stop (1R)")!.price).toBe(99.6);
    // an old signal draws no levels
    expect(
      smcLines(d, 9900 + 7 * 3600).some((x) => x.title.startsWith("SMC BUY")),
    ).toBe(false);
  });

  it("works up to 4h and explains a signal", () => {
    expect([smcMinutes(7), smcMinutes(240), smcMinutes(1440)]).toEqual([
      7,
      240,
      null,
    ]);
    expect(smcWhy(sig)).toBe(
      "2/3: structure up, back into a fair value gap, after a sweep of the lows",
    );
  });
});

describe("smcRecordLine", () => {
  it("says the backtest verdict and the paper record, losing in red", () => {
    const lab = {
      run: 3,
      verdict: "losing",
      trades: 2482,
      avg_r: -0.398,
      win_rate: 22,
    };
    const paper = {
      strategy: "smc_15m",
      closed: 0,
      open: 1,
      wins: 0,
      avg_r: null,
    };
    expect(smcRecordLine({ minutes: 15, tested: true, lab, paper })).toEqual({
      text: "Backtest 15m: losing −0.40R · 2482 trades · paper: none closed yet",
      tone: "neg",
    });
    expect(
      smcRecordLine({
        minutes: 60,
        tested: true,
        lab: { ...lab, verdict: "promising", avg_r: 0.2 },
        paper: null,
      })?.text,
    ).toBe("Backtest 1h: promising +0.20R · 2482 trades");
    expect(
      smcRecordLine({ minutes: 240, tested: true, lab: null, paper: null })
        ?.text,
    ).toBe("Backtest 4h: not run yet");
    expect(
      smcRecordLine({ minutes: 5, tested: false, lab: null, paper: null })
        ?.tone,
    ).toBe("muted");
    expect(smcRecordLine(undefined)).toBeNull();
  });
});

describe("SMC_GUIDE", () => {
  it("explains every word the layer draws", () => {
    const words = SMC_GUIDE.map(([w]) => w);
    for (const w of [
      "BOS",
      "CHoCH",
      "FVG",
      "$ swept",
      "Premium / Discount",
      "OB",
    ])
      expect(words).toContain(w);
    expect(SMC_GUIDE.find(([w]) => w === "CHoCH")?.[1]).toBe(
      "Change of character",
    );
    expect(SMC_GUIDE.every((r) => r.every((x) => x.length > 1))).toBe(true);
  });
});
