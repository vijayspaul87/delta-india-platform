import { describe, expect, it } from "vitest";
import {
  labPeriod,
  labPeriods,
  labTitle,
  labTone,
  codeOpen,
  codeStage,
  codeTone,
  codeWaiting,
  jvTab,
  type JLabRun,
  answerParts,
  budgetPct,
  budgetText,
  clock,
  approveText,
  evidence,
  proposalState,
  undoable,
  istTime,
  mergeSteps,
  newestFirst,
  askKey,
  modelName,
  coreLabel,
  bookLine,
  headsUpSince,
  liveLine,
  readyLine,
  watchStop,
  type JBook,
  routeOf,
  senseOf,
  toolHeat,
  coreMood,
  mood,
  moodText,
  rText,
  type JState,
  type JStep,
} from "./jarvis";

const base: JState = {
  on: true,
  running: true,
  now: { state: "watching" },
  budget: { spent: 0.41, limit: 3 },
  today: { thoughts: 2, asked: 0, actions: 1 },
  models: { fast: "claude-sonnet-5-5", deep: "claude-opus-5-5" },
  tasks: [],
  memory: { counts: {}, latest: [] },
  market: [],
  agents: [],
  kill: false,
  tools: [],
};

const step = (id: number): JStep => ({
  id, task_id: 1, ts: "2026-12-18T10:00:00Z", kind: "tool", title: `s${id}`, detail: null, cost_usd: null,
});

describe("jarvis", () => {
  it("shows its mood: off, watching, thinking, acting, alert", () => {
    expect(mood(undefined)).toBe("off");
    expect(mood({ ...base, on: false })).toBe("off");
    expect(mood({ ...base, running: false })).toBe("off");
    expect(mood(base)).toBe("watching");
    expect(mood({ ...base, now: { state: "reading", tool: "market" } })).toBe("thinking");
    expect(mood({ ...base, now: { state: "acting", tool: "pause_autopilot" } })).toBe("acting");
    expect(mood({ ...base, kill: true })).toBe("alert");
    expect(moodText({ ...base, on: false })).toContain("ANTHROPIC_API_KEY");
    expect(moodText({ ...base, now: { state: "acting", tool: "pause_autopilot" } })).toBe(
      "Acting: pause_autopilot",
    );
    expect(moodText({ ...base, now: { state: "thinking", title: "Losing streak" } })).toBe(
      "Thinking: Losing streak",
    );
  });

  it("budget and model names", () => {
    expect(budgetText(base.budget)).toBe("$0.41 of $3");
    expect(budgetText({ spent: null, limit: 2.5 })).toBe("$0.00 of $2.50");
    expect(budgetPct({ spent: 6, limit: 3 })).toBe(100);
    expect(budgetPct({ spent: 1.5, limit: 3 })).toBe(50);
    expect(modelName("claude-sonnet-5-5")).toBe("Sonnet 5.5");
    expect(modelName("claude-opus-5")).toBe("Opus 5");
    expect(modelName("other")).toBe("other");
    expect(rText(-1.234)).toBe("-1.23R");
    expect(rText(null)).toBe("-");
    expect(clock("2026-12-18T10:02:07")).toBe("10:02:07");
    expect(clock("nope")).toBe("");
  });

  it("feed keeps steps in order without duplicates and caps its length", () => {
    const a = mergeSteps([step(1), step(2)], [step(2), step(3)]);
    expect(a.map((s) => s.id)).toEqual([1, 2, 3]);
    expect(mergeSteps(a, [step(4)], 2).map((s) => s.id)).toEqual([3, 4]);
  });

  it("answers render **bold** without HTML", () => {
    const p = answerParts("**What happened:** four stops <b>x</b>\nplain");
    expect(p[0]).toEqual([
      { bold: true, text: "What happened:" },
      { bold: false, text: " four stops <b>x</b>" },
    ]);
    expect(p[1]).toEqual([{ bold: false, text: "plain" }]);
  });
});

describe("learning on the page", () => {
  it("shows plan / report times in India time and a memory's evidence", () => {
    expect(istTime("03:00")).toBe("08:30 IST");
    expect(istTime("18:00")).toBe("23:30 IST");
    expect(istTime("20:15")).toBe("01:45 IST");
    expect(istTime("bad")).toBe("bad");
    const m = { id: 1, kind: "pattern", symbol: "BTCUSD", text: "t", confidence: 0.6 };
    expect(evidence(m)).toBe("");
    expect(evidence({ ...m, check: "x", samples: 0 })).toBe("checked nightly; no matching trades yet");
    expect(evidence({ ...m, check: "x", samples: 8, agree: 5 })).toBe("5 of 8 trades agreed; a rule after 20+");
    expect(evidence({ ...m, kind: "rule", check: "x", samples: 22, agree: 19 })).toBe("19 of 22 trades agreed (a proven rule)");
  });
});

describe("needs you", () => {
  const p = {
    id: 3, ts: "2026-12-18T10:00:00Z", task_id: 1, kind: "go_live" as const, symbol: "BTCUSD", title: "Go live",
    why: "w", evidence: null, status: "pending" as const, expires_at: "2026-12-19T10:00:00Z", decided_by: null, result: null,
  };
  it("says what approving asks and how long a proposal waits", () => {
    expect(approveText(p)).toBe("Approve (asks for your code)");
    expect(approveText({ ...p, kind: "resume" })).toBe("Approve");
    expect(proposalState(p, Date.parse("2026-12-18T12:00:00Z"))).toBe("waiting for you · 22 h left");
    expect(proposalState({ ...p, status: "approved", decided_by: "user:vijay" })).toBe("approved by vijay");
    expect(proposalState({ ...p, status: "failed", result: "not ready" })).toBe("failed: not ready");
  });
  it("offers undo only for a change that is still in place", () => {
    const step = { id: 1, task_id: 1, ts: "", kind: "act" as const, title: "", detail: { change: 7 }, cost_usd: null };
    const ch = { id: 7, ts: "", task_id: 1, tool: "hold_setup", symbol: "BTCUSD", summary: "s", undone_at: null, undone_by: null };
    expect(undoable(step, [ch])?.id).toBe(7);
    expect(undoable(step, [{ ...ch, undone_at: "x" }])).toBeNull();
    expect(undoable({ ...step, detail: null }, [ch])).toBeNull();
    expect(undoable(step, undefined)).toBeNull();
  });
  it("the core: voice wins over what Jarvis is doing, with a label that says tap to talk", () => {
    expect(coreMood(base, "listening")).toBe("listening");
    expect(coreMood(base, "speaking")).toBe("speaking");
    expect(coreMood(base, "waiting")).toBe("thinking");
    expect(coreMood(undefined, "waiting")).toBe("off");
    expect(coreMood(base, "idle")).toBe("watching");
    expect(coreLabel("watching", true)).toBe("watching · tap to talk");
    expect(coreLabel("watching", false)).toBe("watching");
    expect(coreLabel("off", true)).toBe("offline");
    expect(coreLabel("speaking", true)).toBe("speaking · tap to stop");
  });
  it("neural view: each step's path through senses, neurons, core, tools and outputs", () => {
    const st = (kind: JStep["kind"], detail: Record<string, unknown> | null, task_id: number | null = 1): JStep => ({
      ...step(1), kind, detail, task_id,
    });
    expect(senseOf(st("trigger", { origin: "owner", kind: "ask" }))).toBe("owner");
    expect(senseOf(st("trigger", { origin: "schedule", kind: "plan" }))).toBe("schedule");
    expect(senseOf(st("trigger", { origin: "event", kind: "chart_level_XAUTUSD" }))).toBe("chart");
    expect(senseOf(st("trigger", { origin: "event", kind: "danger_kill.auto" }))).toBe("danger");
    expect(senseOf(st("trigger", { origin: "event", kind: "setup_BTCUSD" }))).toBe("trades");
    const tr = routeOf(st("trigger", { origin: "event", kind: "market_btc.move" }));
    expect(tr.hops.map((h) => h.kind)).toEqual(["sense", "h1", "h2", "core"]);
    expect(routeOf(st("tool", { tool: "market", tier: "read" })).hops).toEqual([
      { kind: "core" }, { kind: "tool", name: "market" }, { kind: "core" },
    ]);
    const paper = routeOf(st("act", { tool: "book_settings", tier: "paper", change: 7 }));
    expect(paper.tone).toBe("paper");
    expect(paper.hops.at(-1)).toEqual({ kind: "out", id: "changes" });
    expect(routeOf(st("act", { tool: "propose", tier: "propose" })).hops.at(-1)).toEqual({ kind: "out", id: "needs" });
    expect(routeOf(st("answer", { text: "x" })).hops.at(-1)).toEqual({ kind: "out", id: "answer" });
    expect(routeOf(st("learn", null)).hops.at(-1)).toEqual({ kind: "out", id: "memory" });
    expect(routeOf(st("skip", null, null)).tone).toBe("skip");
    expect(routeOf(st("error", null)).hops).toEqual([{ kind: "core" }]);
    expect(toolHeat([st("tool", { tool: "market" }), st("act", { tool: "market" }), st("think", { tool: "x" })])).toEqual({ market: 2 });
  });
  it("its own paper book: headline and how far from the live bar", () => {
    const b: JBook = {
      ready: false, trades: 0, avg_r: null, total_r: 0, win_rate: null, pf: null, by_setup: [], open: [], recent: [],
      checks: [{ name: "trades", text: "0 closed trades (need 50)", ok: false }, { name: "drawdown", text: "x", ok: true }],
      verdicts: { agree: 0, agree_right: 0, disagree: 0, disagree_right: 0, accuracy: null, text: "none graded yet" },
    };
    expect(bookLine(b)).toBe("No trades yet");
    expect(readyLine(b)).toBe("1 of 2 readiness checks pass");
    expect(bookLine({ ...b, trades: 1, total_r: -1.04, win_rate: 0, pf: 0 })).toBe("1 trade · -1.04R · 0% won · PF 0.00");
    expect(bookLine({ ...b, trades: 12, total_r: 3.4, win_rate: 0.583, pf: 1.62 })).toBe("12 trades · +3.40R · 58% won · PF 1.62");
    expect(readyLine({ ...b, ready: true })).toContain("may ask you to go live");
  });
  it("its live line: none until it went live, then trades, R and dollars", () => {
    const live = { risk_usd: 2, max_day: 2, trades: 0, total_r: 0, win_rate: null, pnl_usd: 0, recent: [], demoted_at: null, demote_reason: null };
    const b: JBook = {
      ready: true, trades: 60, avg_r: 0.7, total_r: 40, win_rate: 0.66, pf: 2.9, by_setup: [], open: [], recent: [], checks: [],
      verdicts: { agree: 0, agree_right: 0, disagree: 0, disagree_right: 0, accuracy: null, text: "" },
      mode: "paper", live,
    };
    expect(liveLine(b)).toBeNull();
    expect(liveLine({ ...b, mode: "live" })).toBe("LIVE · no closed trades yet · $2 a trade, 2 a day");
    expect(liveLine({ ...b, live: { ...live, trades: 3, total_r: -1.234, pnl_usd: -2.5 } })).toBe("LIVE · 3 trades · -1.23R · -$2.50");
    expect(liveLine({ ...b, live: { ...live, trades: 1, total_r: 1.5, pnl_usd: 3 } })).toBe("LIVE · 1 trade · +1.50R · +$3.00");
  });
  it("your positions: the stop line and where the spoken heads-ups start", () => {
    const p = { symbol: "BTCUSD", long: true, size: 10, entry: 50000, price: 50000, stop: null, target: null };
    expect(watchStop(p)).toBe("NO STOP");
    expect(watchStop({ ...p, stop: 49350 })).toBe("Stop 49,350 (1.3% away)");
    const now = "2026-12-18T10:00:00.000Z";
    expect(headsUpSince(null, now)).toBe(now); // first visit: nothing old is read out
    expect(headsUpSince("2026-12-18T09:55:00.000Z", now)).toBe("2026-12-18T09:55:00.000Z");
    expect(headsUpSince("2026-12-18T06:00:00.000Z", now)).toBe("2026-12-18T09:45:00.000Z"); // 15 min at most
  });
});

describe("backtest lab", () => {
  it("names the run, the period and the verdict tone", () => {
    const run: JLabRun = {
      id: 4,
      status: "done",
      source: "bybit",
      days: 730,
      symbols: ["BTCUSD", "XAUTUSD"],
      created_at: "2026-12-18T10:00:00Z",
      created_by: "agent:jarvis",
      finished_at: null,
      summary: null,
      error: null,
    };
    expect(labTitle(run)).toBe("#4 · 2 years of Bybit history · BTCUSD, XAUTUSD");
    expect(labTitle({ ...run, source: "delta", days: 90, symbols: ["XAUTUSD"] })).toBe(
      "#4 · 90 days of Delta's candles · XAUTUSD",
    );
    expect(labPeriod(1095)).toBe("3 years");
    expect(labPeriod(365)).toBe("365 days");
    expect(labTone("promising")).toBe("pos");
    expect(labTone("losing")).toBe("neg");
    expect(labTone("not proven")).toBe("");
    expect(labTone("too few trades")).toBe("muted");
    expect(labPeriods("bybit", 1095)).toEqual([90, 180, 365, 730, 1095]);
    expect(labPeriods("delta", 730)).toEqual([30, 90, 180, 365, 730]);
    expect(labPeriods("delta", 365)).toEqual([30, 90, 180, 365]);
    expect(labPeriods("bybit", 400)).toEqual([90, 180, 365]);
  });
});

describe("code changes", () => {
  it("names each stage and its tone", () => {
    expect(codeStage("proposed")).toBe("waiting for you");
    expect(codeStage("ready")).toBe("tests passed: ready to merge");
    expect(codeTone("ready")).toBe("pos");
    expect(codeTone("ci_failed")).toBe("neg");
    expect(codeTone("cancelled")).toBe("muted");
    expect(codeTone("sent")).toBe("");
  });
  it("splits moving changes from history", () => {
    expect(codeOpen("merged")).toBe(true);
    expect(codeOpen("deployed")).toBe(false);
    expect(codeOpen("rejected")).toBe(false);
    expect(codeOpen("built")).toBe(false);
    expect(codeStage("built")).toBe("already built (by a Claude session)");
    expect(codeTone("built")).toBe("pos");
  });
});

describe("page tabs", () => {
  it("opens the link's tab, else the last one, else Live", () => {
    expect(jvTab("#lab", "code")).toBe("lab");
    expect(jvTab("", "code")).toBe("code");
    expect(jvTab("#nope", "also-nope")).toBe("live");
    expect(jvTab("", null)).toBe("live");
  });
  it("counts code changes waiting for the owner", () => {
    expect(codeWaiting([{ status: "proposed" }, { status: "ready" }, { status: "sent" }, { status: "deployed" }])).toBe(2);
  });

  it("feed: the latest step at the top", () => {
    expect(newestFirst([{ id: 1 }, { id: 3 }, { id: 2 }]).map((x) => x.id)).toEqual([3, 2, 1]);
  });

  it("ask box: Enter sends, Shift+Enter and typing with an IME do not", () => {
    expect(askKey("Enter", false, false)).toBe("send");
    expect(askKey("Enter", true, false)).toBe("type");
    expect(askKey("Enter", false, true)).toBe("type"); // Hindi / Kannada keyboard choosing a word
    expect(askKey("a", false, false)).toBe("type");
  });
});
