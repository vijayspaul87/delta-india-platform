// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { forgetAll } from "../hooks";
import { type Book, QualityBook } from "./QualityBook";

const book: Book = {
  days: 30, trades: 2, wins: 1, total_r: 1.2, avg_r: 0.6, min_trades: 30, per_week: 0.7, open: 1,
  members: [
    { strategy: "mtf_trend", name: "MTF trend", on: true, why_off: "", in_book: true, trades: 2, total_r: 1.2,
      check: { ahead: 50, usual_drop: 6.3, bad_drop: 12.6, red_pct: 11, drop: 1, verdict: "early" } },
    { strategy: "club_pullback", name: "Club", on: false, why_off: "paused", in_book: true, trades: 12, total_r: -14,
      check: { ahead: 50, usual_drop: 6.3, bad_drop: 12.6, red_pct: 11, drop: 14, verdict: "broken" } },
    { strategy: "conviction_4h", name: "STRONG alerts", on: true, why_off: "", in_book: false, trades: 4, total_r: -2 },
  ],
  list: [
    { id: 2, symbol: "BTCUSD", side: "sell", name: "MTF trend", filled_at: "2026-12-22T10:00:00Z", closed_at: null, r_mult: null },
    { id: 1, symbol: "BTCUSD", side: "buy", name: "MTF trend", filled_at: "2026-12-20T10:00:00Z", closed_at: "2026-12-21T10:00:00Z", r_mult: "2.200" },
  ],
};
const show = async (b: Book) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(b), { status: 200, headers: { "content-type": "application/json" } })));
  render(<QualityBook />);
  return (await screen.findByTestId("quality-book")).textContent!;
};
afterEach(() => {
  forgetAll(); // the page's remembered answer would show in the next test
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the result, who is on, what is only watched, and that it is early", async () => {
  const t = await show(book);
  expect(t).toContain("2 closed, 1 won · 1 open");
  expect(t).toContain("Too few trades to judge: 2 of 30");
  expect(t).toContain("Club paused");
  expect(t).toContain("Worst drop 1R, too early to check");
  expect(t).toContain("worse than bad luck: pause it");
  expect(t).toContain("watched, not in the book");
  expect(screen.getByTestId("quality-trades").textContent).toContain("short · MTF trend: open");
});

it("says so when nothing traded", async () => {
  expect(await show({ ...book, list: [], trades: 0 })).toContain("No trade in this period.");
});
