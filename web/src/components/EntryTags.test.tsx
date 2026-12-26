// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useQuery } from "../hooks";
import { noTarget } from "../paperStats";
import { tradeLive } from "../pages/Bot";
import { EntryTags, type TagBoard } from "./EntryTags";

vi.mock("../hooks", async (orig) => ({ ...(await orig<object>()), useQuery: vi.fn() }));

it("shows each tag beside the other trades, with its verdict", () => {
  const data: TagBoard = {
    days: 90, trades: 60, min_group: 20,
    tags: [
      { tag: "counter_4h", label: "against the 4h trend", n: 25, others: 35, avg_r: -0.4, others_r: 0.1, verdict: "worse" },
      { tag: "far_zone", label: "far from a 30m zone", n: 3, others: 57, avg_r: null, others_r: 0.1, verdict: "few" },
    ],
  };
  vi.mocked(useQuery).mockReturnValue({ data, error: null } as never);
  render(<EntryTags />);
  expect(screen.getByText("clearly worse")).toBeTruthy();
  expect(screen.getByText("too few to judge")).toBeTruthy();
});

it("a trade without a target, its stop at the entry, still shows its real R", () => {
  expect(noTarget("46434.8", "4643.48")).toBe(true);
  expect(noTarget("46434.8", "43152.4")).toBe(false);
  const t = { side: "sell" as const, entry: "46000", stop_loss: "46000", take_profit: "4600", risk_usd: "10", risk_points: 300 };
  expect(tradeLive(t, 45400).r).toBeCloseTo(2);
  expect(tradeLive(t, 45400).usd).toBeCloseTo(20);
});
