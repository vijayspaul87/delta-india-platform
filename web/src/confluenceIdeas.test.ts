import { describe, expect, it } from "vitest";
import { ideaTotals, type ConfluenceIdea } from "./components/ConfluenceIdeas";

const idea = (paper: ConfluenceIdea["paper"]): ConfluenceIdea => ({
  ts: "2026-12-17T10:00:00Z",
  symbol: "BTCUSD",
  side: "buy",
  score: 7,
  max: 8,
  strong: false,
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
