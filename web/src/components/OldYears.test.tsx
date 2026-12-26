// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useQuery } from "../hooks";
import { type OldRow, OldYears } from "./OldYears";

vi.mock("../hooks", async (orig) => ({ ...(await orig<object>()), useQuery: vi.fn() }));
afterEach(cleanup);

const row = (o: Partial<OldRow>): OldRow => ({
  strategy: "confluence", name: "Confluence", verdict: "loser", trades: 523, avg_r: -0.196,
  years: { "2020": [96, -0.21], "2021": [90, -0.21], "2022": [153, -0.1], "2023": [184, -0.26] },
  on: true, live: false, ...o,
});
const show = (rows: OldRow[], losers_on: string[]) => {
  vi.mocked(useQuery).mockReturnValue({ data: { rows, losers_on }, error: null, reload: () => {} } as never);
  render(<OldYears />);
  return screen.getByTestId("old-years").textContent!;
};

it("offers Pause only for a loser that is trading", () => {
  const t = show(
    [
      row({}),
      row({ strategy: "smc_60m", name: "Smart money", on: false }),
      row({ strategy: "ob_zones_7m", name: "OB zones", live: true }),
      row({ strategy: "ob_bands", name: "OB bands", verdict: "plus", avg_r: 0.18 }),
    ],
    ["confluence", "ob_zones_7m"],
  );
  expect(t).toContain("2 bots that lost in every one of these years are still trading.");
  expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Pause", "Pause", "Show the other bots (2)"]);
  expect(t).toContain("LIVE");
  expect(t).not.toContain("OB bands");
  fireEvent.click(screen.getByText(/other bots/));
  expect(screen.getByTestId("old-years").textContent).toContain("OB bands earned, not proven");
});

it("says so when none of the losers trades", () => {
  expect(show([row({ on: false })], [])).toContain("No bot that lost in every one of these years is trading.");
});
