// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { OlderCheck } from "../api";
import { OlderLine } from "./Strategies";

const lost: OlderCheck = {
  verdict: "lost", words: "lost on older prices", ts: "2026-12-20T19:10:00Z", stale: false, real_money: true,
  recent: { days: 180, trades: 41, avg_r: 0.33 },
  older: { days: 500, trades: 92, avg_r: -0.2 },
};
const say = (c: OlderCheck) => {
  render(<OlderLine c={c} />);
  return screen.getByTestId("older-check").textContent!;
};
afterEach(cleanup);

it("warns only when a loser trades real money", () => {
  const t = say(lost);
  expect(t).toContain("-0.20R a trade before (92 trades), +0.33R a trade in the last 180 days (41).");
  expect(t).toContain("Trades real money");
  cleanup();
  expect(say({ ...lost, real_money: false })).not.toContain("Trades real money");
});

it("says when it is out of date or was never tested", () => {
  expect(say({ ...lost, stale: true })).toContain("changed since this test");
  cleanup();
  expect(say({ ...lost, verdict: "unknown", words: "not checked on older prices", real_money: false })).toBe("not checked on older prices");
});
