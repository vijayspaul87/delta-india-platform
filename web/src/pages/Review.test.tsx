// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { forgetAll } from "../hooks";
import type { Scoreboard, Version } from "../components/ExitScoreboard";
import type { Evolve } from "../components/SelfImprovement";
import { approveEffect, type ModelStatus, Review, type WeeklyReview } from "./Review";

const base = { strategy: "mtf_trend", name: "MTF trend", ts: "2026-12-20T20:31:00Z", undone_by: null };
const models: ModelStatus = {
  tasks: [{ task: "Jarvis: your questions", model: "claude-sonnet-5-5" }],
  chain: ["claude-opus-5-5", "claude-sonnet-5-5"],
  switches: [{ ts: "2026-12-20T20:31:00Z", task: "checkin", from_model: "claude-sonnet-5-5", to_model: "claude-haiku-5-5" }],
  check: { ts: "2026-12-20T19:30:00Z", text: "- Newer model available: Opus X.\n- Second line." },
};

const data: WeeklyReview = {
  to_live: [
    { strategy: "mtf_trend", name: "MTF trend", what: "trailing stop (ATR) 10 -> 8", since: "2026-12-10T20:31:00Z", trades: 4, need: 10, avg_r: 0.4 },
  ],
  models,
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

const evolve: Evolve = {
  on: true,
  note: "",
  bots: [
    {
      strategy: "confluence_wide", name: "Confluence with room", exits: ["leave when the 4h trend turns"],
      trial: { what: "trailing stop further behind (1.5x)", phase: "testing", done: 7, need: 20, gain: 0.12, why: "x" },
    },
    { strategy: "conviction_4h", name: "STRONG alerts", exits: [], trial: null },
  ],
  history: [
    { id: 4, ts: "2026-12-20T20:31:00Z", status: "good", name: "Confluence with room", what: "leave when the 4h trend turns", note: "held up", can_undo: true },
    { id: 3, ts: "2026-12-10T20:31:00Z", status: "dropped", name: "STRONG alerts", what: "first stop wider (1.5x)", note: "not clearly better", can_undo: false },
  ],
};

const v = (what: string, avg: number, gain: number, x: Partial<Version> = {}): Version => ({
  key: what, what, own: false, in_use: false, avg_r: avg, won: 4, ideas: 30, usd: avg * 200, gain_r: gain, gain_usd: gain * 200,
  verdict: "luck", ...x,
});
const board: Scoreboard = {
  days: 180,
  waiting: 3,
  bots: [
    {
      strategy: "confluence_wide", name: "Confluence with room", ideas: 30, running: 4, weeks: 3, symbols: { BTCUSD: 12, XAUTUSD: 18 },
      versions: [
        v("trailing stop further behind (2x)", 0.31, 0.1),
        ...[1, 2, 3, 4, 5].map((i) => v(`version ${i}`, 0.3 - i / 100, 0.05)),
        v("its own exits", 0.21, 0, { own: true, in_use: true, verdict: "own" }),
      ],
    },
  ],
};

let calls: string[] = [];
const show = async (d: WeeklyReview) => {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push(`${init.method} ${url}`);
      const body = init.method !== "GET" ? { detail: "Undone" } : url.includes("/review/evolve") ? evolve : url.includes("/review/scoreboard") ? board : d;
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    }),
  );
  render(<Review />);
  await screen.findByTestId("last-run");
};

afterEach(() => {
  forgetAll(); // the page's remembered answer would show in the next test
  cleanup();
  vi.unstubAllGlobals();
});

describe("weekly review", () => {
  it("offers Undo only where it can work, and calls the paper route", async () => {
    await show(data);
    const rows = screen.getAllByTestId("paper-change");
    expect(rows).toHaveLength(3);
    expect(rows.flatMap((r) => within(r).queryAllByText("Undo"))).toHaveLength(1);
    expect(rows[1]!.textContent).toContain("undo the newer change first");
    expect(rows[2]!.textContent).toContain("undone by v");
    await act(async () => {
      fireEvent.click(within(rows[0]!).getByText("Undo"));
    });
    expect(calls).toContain("POST /review/paper/3/undo");
  });

  it("applies a live suggestion only on a tap, through the proposal route", async () => {
    await show(data);
    expect(calls.filter((x) => !x.startsWith("GET"))).toEqual([]);
    expect(screen.getByTestId("suggestion").textContent).toContain("changes real trades and asks for your code");
    await act(async () => {
      fireEvent.click(screen.getByText("Approve"));
    });
    expect(calls).toContain("POST /jarvis/proposals/9/approve");
  });

  it("shows how far paper settings are from a card, with nothing to press", async () => {
    await show(data);
    const t = screen.getByTestId("to-live");
    expect(t.textContent).toContain("trailing stop (ATR) 10 -> 8. 4 of 10 paper trades since");
    expect(t.textContent).toContain("+0.40R each");
    expect(t.querySelectorAll("button")).toHaveLength(0);
  });

  it("shows the Claude models, with nothing to press", async () => {
    await show(data);
    const m = screen.getByTestId("models");
    expect(m.textContent).toContain("Jarvis: your questions: Sonnet 5.5");
    expect(m.textContent).toContain("Opus 5.5, then Sonnet 5.5");
    expect(m.textContent).toContain("checkin: Sonnet 5.5 was gone, Haiku 5.5 answered");
    expect(m.textContent).toContain("Newer model available: Opus X.");
    expect(m.querySelectorAll("button, input, select")).toHaveLength(0);
  });

  it("self-improvement: what is tested, an undo for what is in use, and one switch", async () => {
    await show(data);
    const c = await screen.findByTestId("self-improvement");
    expect(c.textContent).toContain('testing "trailing stop further behind (1.5x)": 7 of 20 new trades, +0.12R a trade');
    expect(c.textContent).toContain("STRONG alerts: nothing to test yet");
    expect(c.querySelectorAll("button")).toHaveLength(1);
    await act(async () => {
      fireEvent.click(screen.getByText("Turn off"));
    });
    expect(calls).toContain("PUT /review/evolve");
  });

  it("scoreboard: the best few and always the bot's own exits, the rest behind a button", async () => {
    await show(data);
    const c = await screen.findByTestId("scoreboard-confluence_wide");
    expect(c.textContent).toContain("30 ideas over 3 weeks");
    expect(c.textContent).toContain("Ahead now: trailing stop further behind (2x), +0.10R");
    expect(c.querySelectorAll("tbody tr")).toHaveLength(5);
    expect(c.querySelector("tbody tr:last-child")?.textContent).toContain("its own exits");
    await act(async () => {
      fireEvent.click(within(c).getByText("Show all 7"));
    });
    expect(c.querySelectorAll("tbody tr")).toHaveLength(7);
  });

  it("says so when there is nothing", async () => {
    await show({ days: 7, to_live: [], changes: [], last_run: null, suggestions: [], models: { ...models, switches: [], check: null } });
    expect(screen.getByText("Nothing to decide.")).toBeTruthy();
    expect(screen.getByText("No paper changes in this period.")).toBeTruthy();
    expect(screen.getByText("None: every model answered.")).toBeTruthy();
    expect(approveEffect({ state: "paper" })).toContain("not live now");
  });
});
