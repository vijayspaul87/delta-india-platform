import { describe, expect, it } from "vitest";
import {
  collectLevels,
  dailyLoss,
  freshSignal,
  levelIdeas,
  lotsForRisk,
  nearestLevels,
  type Level,
  type LevelIdea,
} from "./levels";

describe("collectLevels", () => {
  it("takes FRVP POCs and gaps, zones and the value area", () => {
    const l = collectLevels(
      [{ name: "FRVP 1", poc: 100, gaps: [{ lo: 110, hi: 115 }] }],
      [{ side: "bear", top: 130, btm: 125 }],
      { vah: 120, poc: 105, val: 90 },
    );
    expect(l.map((x) => x.label)).toEqual([
      "FRVP 1 POC",
      "FRVP 1 gap top",
      "FRVP 1 gap bottom",
      "Supply top",
      "Supply bottom",
      "VAH",
      "VA POC",
      "VAL",
    ]);
    expect(l[3]!.kind).toBe("supply");
  });
  it("a broken zone flips", () => {
    const l = collectLevels([], [{ side: "bull", top: 2, btm: 1, breaker: true }], null);
    expect(l.map((x) => x.label)).toEqual(["Supply top", "Supply bottom"]);
  });
  it("drops bad prices", () => {
    expect(collectLevels([{ name: "F", poc: NaN, gaps: [] }], [], null)).toEqual([]);
  });
});

describe("nearestLevels", () => {
  const lv = collectLevels(
    [{ name: "FRVP 1", poc: 100, gaps: [] }],
    [{ side: "bull", top: 95, btm: 90 }],
    { vah: 110, poc: 100.2, val: 80 },
  );
  it("splits above and below, nearest first", () => {
    const r = nearestLevels(lv, 102, 2);
    expect(r.above.map((x) => x.price)).toEqual([110]);
    expect(r.below.map((x) => x.price)).toEqual([100.2, 100]);
  });
  it("folds levels close together into one", () => {
    const r = nearestLevels(lv, 102, 2, 0.5);
    expect(r.below[0]!.label).toBe("VA POC · FRVP 1 POC");
    expect(r.below[1]!.price).toBe(95);
  });
});

describe("lotsForRisk", () => {
  it("floors to whole lots, at least 1", () => {
    expect(lotsForRisk(50, 200, 0.001)).toBe(250);
    expect(lotsForRisk(10, 300, 0.001)).toBe(33);
    expect(lotsForRisk(0.01, 300, 0.001)).toBe(1);
    expect(lotsForRisk(50, 0, 0.001)).toBe(1);
  });
});

describe("dailyLoss", () => {
  it("uses the % cap when set", () => {
    expect(dailyLoss(1000, 980, 500, 3)).toEqual({ used: 20, cap: 30, left: 10, close: false });
  });
  it("falls back to max_daily_loss and flags when close", () => {
    expect(dailyLoss(1000, 920, 100, 0)).toEqual({ used: 80, cap: 100, left: 20, close: true });
  });
  it("profit means nothing used", () => {
    expect(dailyLoss(1000, 1100, 100, null)?.used).toBe(0);
  });
  it("null without data", () => {
    expect(dailyLoss(null, 1, 1, 1)).toBeNull();
    expect(dailyLoss(1, 1, null, null)).toBeNull();
  });
});

describe("levelIdeas", () => {
  const L = (price: number, label: string): Level => ({ price, label, kind: "poc" });
  it("long stops at support and targets the first resistance paying 1.5R", () => {
    const [long, short] = levelIdeas([L(105, "a1"), L(116, "a2")], [L(90, "b1")], 100) as [
      LevelIdea,
      LevelIdea,
    ];
    expect(long.side).toBe("long");
    expect(long.sl.label).toBe("b1");
    expect(long.tp.label).toBe("a2"); // 5 pts is only 0.5R; 16 pts is 1.6R
    expect(long.rr).toBe(1.6);
    expect(short.sl.label).toBe("a1");
    expect(short.tp.label).toBe("b1");
    expect(short.rr).toBe(2);
  });
  it("falls back to the nearest target and needs both sides", () => {
    expect(levelIdeas([L(102, "a")], [L(90, "b")], 100)[0]?.tp.label).toBe("a");
    expect(levelIdeas([L(102, "a")], [], 100)).toEqual([]);
  });
});

describe("freshSignal", () => {
  const s = (time: number, side: "buy" | "sell", status = "idea") => ({
    time,
    side,
    entry: 100,
    stop: side === "buy" ? 95 : 105,
    target_2r: side === "buy" ? 110 : 90,
    status,
  });
  it("takes the newest idea or confluence within the age limit", () => {
    const r = freshSignal([s(1000, "buy"), s(2000, "sell", "filtered"), s(1500, "sell")], 101, 3000);
    expect(r?.sig.time).toBe(1500);
    expect(r?.slPts).toBe(4);
    expect(r?.tpPts).toBe(11);
    expect(r?.live).toBe(true);
  });
  it("takes a FRVP POC retest too", () => {
    expect(freshSignal([s(1000, "buy"), s(1500, "sell", "frvp")], 101, 3000)?.sig.status).toBe("frvp");
  });
  it("drops old signals and flags ones price has run past", () => {
    expect(freshSignal([s(0, "buy")], 100, 99_999)).toBeNull();
    expect(freshSignal([s(1000, "buy")], 111, 1100)?.live).toBe(false);
  });
});
