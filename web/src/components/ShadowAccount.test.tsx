// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useQuery } from "../hooks";
import { type Shadow, ShadowAccount } from "./ShadowAccount";

vi.mock("../hooks", async (orig) => ({ ...(await orig<object>()), useQuery: vi.fn() }));
afterEach(cleanup);
const show = (data: Shadow) => {
  vi.mocked(useQuery).mockReturnValue({ data, error: null } as never);
  render(<ShadowAccount days={90} />);
  return screen.getByTestId("shadow-account").textContent!;
};

it("shows each rule against your own result, and when it may be luck", () => {
  const t = show({
    trades: 25, net: -40, min_trades: 20, left_out: 2,
    rules: [
      { rule: "hands_off", name: "Hands off", net: 10, difference: 50, skipped: 0, verdict: "better" },
      { rule: "calm", name: "Calm", net: -45, difference: -5, skipped: 3, verdict: "same" },
    ],
  });
  expect(t).toContain("50.00 $ more) clearly better");
  expect(t).toContain("5.00 $ less, 3 trades skipped) could be luck");
  expect(t).toContain("2 trades left out");
});

it("says so without trades", () => {
  expect(show({ trades: 0, net: 0, min_trades: 20, left_out: 0, rules: [] })).toContain("No trade with stored prices");
});
