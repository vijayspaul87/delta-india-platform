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
    expect(m.map((x) => x.text)).toEqual(["CHoCH↑", "$", "BUY 2/3"]);
    expect(m[2]).toMatchObject({
      position: "belowBar",
      shape: "arrowUp",
      time: 9000,
    });
    // on a 1h chart a 15m time floors to the hour
    expect(smcMarkers(d, 60)[2]!.time).toBe(7200);
    expect(smcMarkers(undefined, 15)).toEqual([]);
  });

  it("stays readable on a busy chart: only the newest marks are labelled, sweeps merge", () => {
    const ev = (i: number) =>
      ({
        time: i * 900,
        kind: i % 3 ? "BOS" : "CHoCH",
        side: "up",
        level: 1,
        from: 0,
      }) as const;
    const busy: SmcData = {
      ...d,
      events: [0, 1, 2, 3, 4, 5, 6].map(ev),
      // three sweeps of the highs within a few bars, one of the lows, one of the highs a day on
      sweeps: [
        { time: 900, side: "down", level: 1 },
        { time: 1800, side: "down", level: 1 },
        { time: 3600, side: "down", level: 1 },
        { time: 4500, side: "up", level: 1 },
        { time: 90000, side: "down", level: 1 },
      ],
      signals: [1, 2, 3, 4, 5].map((i) => ({ ...sig, time: i * 9000 })),
    };
    const m = smcMarkers(busy, 15);
    const structure = m.filter((x) => x.shape === "square");
    expect(structure).toHaveLength(7); // every break is still marked
    expect(structure.map((x) => x.text)).toEqual([
      "",
      "",
      "",
      "CHoCH↑",
      "BOS↑",
      "BOS↑",
      "CHoCH↑",
    ]);
    const sweeps = m.filter((x) => x.shape === "circle");
    expect(sweeps.map((x) => [x.time, x.text])).toEqual([
      [900, ""],
      [4500, "$"],
      [90000, "$"],
    ]);
    const sigs = m.filter((x) => x.shape === "arrowUp");
    expect(sigs.map((x) => x.text)).toEqual([
      "",
      "",
      "BUY 2/3",
      "BUY 2/3",
      "BUY 2/3",
    ]);
    expect(Math.max(...m.map((x) => x.text?.length ?? 0))).toBeLessThanOrEqual(
      8,
    );
  });

  it("draws the gaps near price, the range middle and a fresh signal's levels", () => {
    const l = smcLines(d, 9900 + 600);
    // each gap is named once, on the edge the price meets first; quiet levels have no axis tag
    expect(l.map((x) => x.title)).toEqual([
      "",
      "FVG↓",
      "FVG↑",
      "",
      "EQ",
      "SMC BUY",
      "SMC stop",
      "SMC 2R",
    ]);
    expect(l.slice(0, 5).every((x) => x.axis === false)).toBe(true);
    expect(l.find((x) => x.title === "SMC stop")!.price).toBe(99.6);
    // a sell's entry line is in the sell colour; only the nearest gap each side is drawn
    const sell = smcLines(
      {
        ...d,
        gaps: [...d.gaps, { side: "down", top: 120, btm: 119, since: 8000 }],
        signals: [{ ...sig, side: "sell" }],
      },
      9900,
    );
    expect(sell.find((x) => x.title === "SMC SELL")!.color).toBe("#db2777");
    expect(sell.some((x) => x.price === 120)).toBe(false);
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
