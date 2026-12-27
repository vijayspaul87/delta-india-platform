// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { bestAndWorst, headline, type Missed } from "./missedIdeas";
import { filterIdeas, ideaTotals, type Idea } from "./components/IdeasPanel";

const idea = (paper: Idea["paper"], type = "confluence", strong = false): Idea => ({
  type,
  ts: "2026-12-17T10:00:00Z",
  symbol: "BTCUSD",
  side: "buy",
  score: 7,
  max: 8,
  strong,
  entry: 100,
  stop: 95,
  target_2r: 110,
  trend: "up",
  paper,
});

describe("ideaTotals", () => {
  it("counts closed paper trades, wins and R; open and untraded ideas only count as ideas", () => {
    const t = ideaTotals([
      idea({ result: "tp", pnl_usd: "10", r: 2, exit_price: "110" }),
      idea({ result: "sl", pnl_usd: "-5", r: -1, exit_price: "95" }),
      idea({ result: "open", pnl_usd: null, r: null, exit_price: null }),
      idea(null),
    ]);
    expect(t).toEqual({ ideas: 4, closed: 2, wins: 1, r: 1 });
  });
});

describe("filterIdeas", () => {
  it("one type, STRONG confluence only, or all", () => {
    const ideas = [idea(null), idea(null, "confluence", true), idea(null, "missed_near")];
    expect(filterIdeas(ideas, "all")).toHaveLength(3);
    expect(filterIdeas(ideas, "confluence")).toHaveLength(2);
    expect(filterIdeas(ideas, "confluence_strong")).toHaveLength(1);
    expect(filterIdeas(ideas, "missed_near")).toHaveLength(1);
  });
});

describe("missed ideas", () => {
  const m = (closed: number, ideas: number) =>
    ({ days: 14, total: { ideas, closed, target: 1, stop: 2 } }) as unknown as Missed;
  it("says plainly how they ended", () => {
    expect(headline(m(3, 5))).toBe("3 of 5 missed ideas have finished: 1 would have hit the target, 2 the stop.");
    expect(headline(m(0, 5))).toContain("none finished yet");
    expect(headline(m(0, 0))).toContain("No missed ideas");
  });
  it("names the best and worst type, not the trend rows", () => {
    const g = (key: string, pnl_usd: number, closed = 1) => ({ key, pnl_usd, closed });
    const x = { groups: [g("missed_retest", -1), g("frvp_poc", 2), g("with_trend", 9), g("missed_near", 5, 0)] } as unknown as Missed;
    expect(bestAndWorst(x).best?.key).toBe("frvp_poc");
    expect(bestAndWorst(x).worst?.key).toBe("missed_retest");
    expect(bestAndWorst(undefined)).toEqual({ best: undefined, worst: undefined });
  });
});
