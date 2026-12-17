import { describe, expect, it } from "vitest";
import { groupStats, paperStats, pfText, type PaperTrade } from "./paperStats";

let id = 0;
const t = (pnl: number | null, strategy = "a", closedAt = "", side: "long" | "short" = "long") =>
  ({
    key: `paper:${++id}`,
    id,
    strategy,
    symbol: "BTCUSD",
    side,
    size: 1,
    entry: "1",
    exit_price: "1",
    stop_loss: "1",
    take_profit: "1",
    risk_usd: "5",
    pnl_usd: pnl === null ? null : String(pnl),
    r_multiple: pnl === null ? null : String(pnl / 5),
    result: null,
    status: pnl === null ? "open" : "closed",
    setup_id: "x",
    entry_kind: "market",
    opened_at: "2026-12-01T00:00:00Z",
    closed_at: pnl === null ? null : closedAt || `2026-12-01T00:00:${String(id).padStart(2, "0")}Z`,
    duration_s: 60,
    note: null,
  }) satisfies PaperTrade;

describe("paperStats", () => {
  it("wins, losses, profit factor, expectancy, drawdown, streaks", () => {
    const s = paperStats([t(10), t(10), t(-5), t(-5), t(-5), t(20), t(null)]);
    expect(s.closed).toBe(6);
    expect(s.open).toBe(1);
    expect(s.wins).toBe(3);
    expect(s.winRate).toBe(50);
    expect(s.net).toBe(25);
    expect(s.profitFactor).toBeCloseTo(40 / 15);
    expect(s.expectancy).toBeCloseTo(25 / 6);
    expect(s.avgR).toBeCloseTo(5 / 6);
    expect(s.avgLoss).toBe(-5);
    expect(s.maxDrawdown).toBe(15); // 20 -> 5
    expect(s.bestStreak).toBe(2);
    expect(s.worstStreak).toBe(3);
    expect(s.equity.map((e) => e.v)).toEqual([10, 20, 15, 10, 5, 25]);
  });
  it("orders by close time", () => {
    const s = paperStats([t(-5, "a", "2026-12-02T00:00:00Z"), t(10, "a", "2026-12-01T00:00:00Z")]);
    expect(s.equity.map((e) => e.v)).toEqual([10, 5]);
  });
  it("no losses: infinite profit factor; nothing closed: nulls", () => {
    expect(paperStats([t(3)]).profitFactor).toBe(Infinity);
    const e = paperStats([t(null)]);
    expect(e.winRate).toBeNull();
    expect(e.profitFactor).toBeNull();
    expect(e.maxDrawdown).toBe(0);
  });
});

describe("groupStats / pfText", () => {
  it("groups, best net first", () => {
    const g = groupStats([t(-5, "a"), t(10, "b"), t(5, "b")], (x) => x.strategy);
    expect(g.map((x) => [x.name, x.s.net])).toEqual([
      ["b", 15],
      ["a", -5],
    ]);
  });
  it("formats", () => {
    expect(pfText(null)).toBe("—");
    expect(pfText(Infinity)).toBe("∞");
    expect(pfText(1.234)).toBe("1.23");
  });
});
