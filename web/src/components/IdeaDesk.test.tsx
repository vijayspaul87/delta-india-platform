// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { forgetAll } from "../hooks";
import { type Desk, type DeskIdea, IdeaDesk } from "./IdeaDesk";
import { isIdeaStrategy, strategyLabel } from "../strategyNames";

const none = { n: 0, avg_r: null, total_r: 0, wins: 0 };
const idea = (o: Partial<DeskIdea>): DeskIdea => ({
  id: 41, created_at: "2026-12-26T21:00:00Z", symbol: "BTCUSD", title: "EMA 10 retest", why: "Dips get bought.",
  rules: "BUY on 4h candles.", status: "paper", note: "held", paused: false, open: 1, paper: none,
  test: { older: { n: 61, avg_r: 0.39, total_r: 24, wins: 20 }, exam: { n: 18, avg_r: 0.41, total_r: 7, wins: 6 },
    before: { n: 148, avg_r: 0.36, total_r: 53, wins: 50 },
    older_days: 505, exam_days: 180 },
  ...o,
});
const desk: Desk = {
  ideas: [idea({}), idea({ id: 3, title: "Day break", status: "failed", note: "did not hold lately" })],
  run: { created_at: "2026-12-26T21:00:00Z", status: "done", note: "42 ideas tested, 2 passed" },
  counts: { paper: 1, failed: 1 }, tested: 42, max_paper: 8, judge_n: 30,
};
const show = async (d: Desk) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(d), { status: 200, headers: { "content-type": "application/json" } })));
  render(<IdeaDesk />);
  return (await screen.findByTestId("idea-desk")).textContent!;
};
afterEach(() => {
  forgetAll(); // the page's remembered answer would show in the next test
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the running idea with its tests and how far the proof is; failures on request", async () => {
  const t = await show(desk);
  expect(t).toContain("#41 EMA 10 retest");
  expect(t).toContain("no trades yet · 1 open · 0 of 30 trades to a verdict");
  expect(t).toContain("last 180 days: +0.41R a trade (18)");
  expect(t).toContain("2020 to 2023: +0.36R a trade (148)");
  expect(t).not.toContain("Day break");
  fireEvent.click(screen.getByText(/did not make it \(1\)/));
  expect(screen.getByTestId("desk-failed").textContent).toContain("Day break");
});

it("says how sure it is that a record is not luck", async () => {
  const s = { n: 34, avg_r: 0.3, total_r: 10, wins: 15 };
  const t = await show({ ...desk, ideas: [idea({ paper: s, luck_paper: 0.819 })], together: { ...s, n: 90, not_luck: 0.97 } });
  expect(t).toContain("81% sure it is not luck (needs 95%)");
  expect(screen.getByTestId("desk-together").textContent).toContain("+0.30R a trade (90) · 97% sure");
});

it("cannot be asked twice while Claude is working", async () => {
  await show({ ...desk, ideas: [], run: { ...desk.run!, status: "running" } });
  expect(screen.getByText("Claude is working…").hasAttribute("disabled")).toBe(true);
  expect(screen.getByText("No idea is on paper yet.")).toBeTruthy();
});

it("names the strategy", () => {
  expect(strategyLabel("ai_idea_41")).toBe("Claude's idea #41");
  expect(isIdeaStrategy("ai_idea_41")).toBe(true);
});
