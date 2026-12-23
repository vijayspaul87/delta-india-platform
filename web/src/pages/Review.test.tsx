// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { approveEffect, Review, type WeeklyReview } from "./Review";

const base = { strategy: "mtf_trend", name: "MTF trend", ts: "2026-12-20T20:31:00Z", undone_by: null };
const data: WeeklyReview = {
  days: 7,
  changes: [
    { ...base, id: 3, evidence: { title: "trail 10 -> 8", why: "+0.35R vs +0.20R" }, undone: false, can_undo: true },
    { ...base, id: 2, evidence: { title: "trail 12 -> 10", why: "x" }, undone: false, can_undo: false },
    { ...base, id: 1, evidence: { title: "target 0 -> 3", why: "x" }, undone: true, undone_by: "user:v", can_undo: false },
  ],
  last_run: { ts: "2026-12-20T20:31:00Z", status: "done", results: [{ strategy: "mtf_trend", verdict: "keep", note: "no better setting" }] },
  suggestions: [
    { id: 9, strategy: "ob_bands", name: "OB bands", title: "Tune OB bands", why: "better", state: "live", expires_at: "2026-12-27T00:00:00Z" },
  ],
};

let calls: string[] = [];
const show = async (d: WeeklyReview) => {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push(`${init.method} ${url}`);
      const body = init.method === "GET" ? d : { detail: "Undone" };
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    }),
  );
  render(<Review />);
  await screen.findByTestId("last-run");
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("weekly review", () => {
  it("offers Undo only where it can work, and calls the paper route", async () => {
    await show(data);
    const rows = screen.getAllByTestId("paper-change");
    expect(rows).toHaveLength(3);
    expect(screen.getAllByText("Undo")).toHaveLength(1);
    expect(rows[1]!.textContent).toContain("undo the newer change first");
    expect(rows[2]!.textContent).toContain("undone by v");
    await act(async () => {
      fireEvent.click(screen.getByText("Undo"));
    });
    expect(calls).toContain("POST /review/paper/3/undo");
  });

  it("applies a live suggestion only on a tap, through the proposal route", async () => {
    await show(data);
    expect(calls).toEqual(["GET /review/weekly?days=7"]);
    expect(screen.getByTestId("suggestion").textContent).toContain("changes real trades and asks for your code");
    await act(async () => {
      fireEvent.click(screen.getByText("Approve"));
    });
    expect(calls).toContain("POST /jarvis/proposals/9/approve");
  });

  it("says so when there is nothing", async () => {
    await show({ days: 7, changes: [], last_run: null, suggestions: [] });
    expect(screen.getByText("Nothing to decide.")).toBeTruthy();
    expect(screen.getByText("No paper changes in this period.")).toBeTruthy();
    expect(approveEffect({ state: "paper" })).toContain("not live now");
  });
});
