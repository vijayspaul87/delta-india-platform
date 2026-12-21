import { describe, expect, it } from "vitest";
import { bigMarkers, money, wallLines, type BigFlow } from "./bigflow";

const d: BigFlow = {
  symbol: "BTCUSD",
  contract_value: 0.001,
  hours: 24,
  threshold: 300,
  trades: [
    {
      time: 600,
      side: "buy",
      size: 1000,
      price: 50000,
      prints: 2,
      usd: 50_000,
    },
    {
      time: 1260,
      side: "sell",
      size: 9000,
      price: 49990,
      prints: 3,
      usd: 449_910,
    },
  ],
  walls: [
    {
      side: "buy",
      price: 49800,
      size: 9400,
      max_size: 9400,
      mult: 23.5,
      live: true,
      usd: 468_120,
      minutes: 5,
      seen: 11,
      first: 0,
      last: 300,
    },
    {
      side: "sell",
      price: 50300,
      size: 6000,
      max_size: 6000,
      mult: 15,
      live: false,
      usd: 301_800,
      minutes: 2,
      seen: 5,
      first: 0,
      last: 120,
    },
  ],
};

describe("big orders layer", () => {
  it("formats sizes", () => {
    expect(money(1_240_000, 1)).toBe("$1.24M");
    expect(money(350_400, 1)).toBe("$350k");
    expect(money(null, 1234)).toBe("1,234 ct");
  });
  it("draws big trades as bubbles on their bars, bigger for bigger", () => {
    const m = bigMarkers(d, 15);
    expect(m.map((x) => [x.time, x.position, x.text])).toEqual([
      [0, "belowBar", "B $50k"],
      [900, "aboveBar", "S $450k"],
    ]);
    expect(m[1]!.size).toBeGreaterThan(m[0]!.size ?? 0);
    expect(bigMarkers(undefined, 15)).toEqual([]);
  });
  it("draws only the walls still in the book", () => {
    expect(wallLines(d)).toEqual([
      { price: 49800, color: "#16a34a", title: "Buy wall $468k · 5m" },
    ]);
  });
});
