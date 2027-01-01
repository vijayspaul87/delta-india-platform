// Jarvis page helpers (pure, tested in jarvis.test.ts).

export interface JStep {
  id: number;
  task_id: number | null;
  ts: string;
  kind: "trigger" | "think" | "tool" | "act" | "answer" | "learn" | "error" | "skip";
  title: string;
  detail: Record<string, unknown> | null;
  cost_usd: number | null;
}

export interface JTask {
  id: number;
  created_at: string;
  origin: "owner" | "event" | "schedule";
  trigger: string;
  title: string;
  model: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  rounds: number;
  cost_usd: number | null;
  answer: string | null;
  error: string | null;
  finished_at: string | null;
}

export interface JMemory {
  id: number;
  kind: string;
  symbol: string | null;
  text: string;
  confidence: number | null;
  check?: string | null;
  samples?: number;
  agree?: number;
}

export interface JProposal {
  id: number;
  ts: string;
  task_id: number | null;
  kind:
    | "go_live" // old cards of the removed autopilot
    | "live_risk"
    | "resume"
    | "jarvis_live"
    | "risk_limits"
    | "plan_off"
    | "strategy_params"
    | "alert_trust"
    | "self_improve"
    | "all_alerts"
    | "paper_all";
  symbol: string;
  title: string;
  why: string;
  evidence: string | null;
  status: "pending" | "approved" | "rejected" | "expired" | "failed";
  expires_at: string;
  decided_by: string | null;
  result: string | null;
}

export interface JChange {
  id: number;
  ts: string;
  task_id: number | null;
  tool: string;
  symbol: string | null;
  summary: string;
  undone_at: string | null;
  undone_by: string | null;
}

export interface JIdea {
  id: number;
  ts: string;
  task_id: number | null;
  title: string;
  why: string;
  evidence: string | null;
  status: "open" | "done" | "dismissed" | "sent";
  code_change_id?: number | null;
}

export interface JDeskSymbol {
  symbol: string;
  regime: { score: number | null; zone: string; days: number; parts: { name: string; score: number | null; signal: string }[] };
  circuit: { state: string; today_r: number; week_r: number; streak: number; rules: { rule: string; detail: string; until: string }[] };
}

export interface JState {
  on: boolean;
  running: boolean;
  now: { state?: string; task?: number; title?: string; tool?: string; round?: number } | null;
  budget: { spent: number | null; limit: number };
  today: { thoughts: number; asked: number; actions: number };
  models: { fast: string; deep: string; ask?: string };
  schedule?: { plan_utc: string; report_utc: string; promote: { confidence: number; trades: number } };
  tasks: JTask[];
  memory: {
    counts: Record<string, number>;
    latest: JMemory[];
  };
  market: { symbol: string; price: number | null; today_r: number | null; open: number }[];
  agents: { name: string; up: boolean }[];
  kill: boolean;
  tools: { name: string; tier: string; about: string }[];
  proposals?: JProposal[];
  changes?: JChange[];
  ideas?: JIdea[];
  desk?: { symbols: JDeskSymbol[] };
  book?: JBook;
  env?: string;
  watching?: JWatch[];
}

/** One of the owner's own positions (opened by hand) that Jarvis watches. */
export interface JWatch {
  symbol: string;
  long: boolean;
  size: number;
  entry: number | null;
  price: number | null;
  stop: number | null;
  target: number | null;
}

/** A heads-up the app reads aloud (GET /jarvis/heads-up). */
export interface JHeadsUp {
  key: string;
  ts: string;
  title: string;
  text: string;
  task?: number;
  proposal?: number;
  backtest?: number;
}

/** "Stop 59,200 (1.3% away)" / "NO STOP" for a watched position. */
export function watchStop(p: JWatch): string {
  if (p.stop === null) return "NO STOP";
  if (!p.price) return `Stop ${p.stop.toLocaleString("en-US")}`;
  const pct = (Math.abs(p.price - p.stop) / p.price) * 100;
  return `Stop ${p.stop.toLocaleString("en-US")} (${pct.toFixed(1)}% away)`;
}

/** Where to start the heads-up feed: the saved time, but never more than 15 minutes back
 * (a phone opened hours later should not read out old news). */
export function headsUpSince(saved: string | null, serverNow: string): string {
  if (!saved) return serverNow;
  const floor = Date.parse(serverNow) - 15 * 60_000;
  const t = Date.parse(saved);
  return Number.isFinite(t) && t > floor ? saved : new Date(floor).toISOString();
}

export type Mood = "off" | "watching" | "thinking" | "acting" | "alert" | "listening" | "speaking";
export type Voice = "idle" | "listening" | "waiting" | "speaking";

/** The core's mood with the voice on top: listening / speaking win over what Jarvis does. */
export function coreMood(s: JState | undefined, voice: Voice): Mood {
  if (voice === "listening") return "listening";
  if (voice === "speaking") return "speaking";
  const m = mood(s);
  return voice === "waiting" && m !== "off" && m !== "alert" ? "thinking" : m;
}

/** The short line under the core. */
export function coreLabel(m: Mood, canTalk: boolean): string {
  if (m === "listening") return "listening…";
  if (m === "speaking") return "speaking · tap to stop";
  if (m === "off") return "offline";
  return canTalk ? `${m} · tap to talk` : m;
}

/** What the core shows: off, watching (idle), thinking (reading too), acting, alert. */
export function mood(s: JState | undefined): Mood {
  if (!s || !s.on || !s.running) return "off";
  if (s.kill) return "alert";
  const st = s.now?.state;
  if (st === "acting") return "acting";
  if (st === "thinking" || st === "reading") return "thinking";
  return "watching";
}

export function moodText(s: JState | undefined): string {
  if (!s) return "Connecting…";
  if (!s.on) return "Off: the server has no ANTHROPIC_API_KEY";
  if (!s.running) return "Not running: start the jarvis container";
  const m = mood(s);
  if (m === "alert") return "Kill switch is ON: needs you";
  const n = s.now;
  if (m === "acting") return `Acting: ${n?.tool ?? "…"}`;
  if (m === "thinking")
    return n?.tool ? `Reading ${n.tool} · ${n.title ?? ""}` : `Thinking: ${n?.title ?? "…"}`;
  return "Watching the market and the agents";
}

export const KIND_LABEL: Record<JStep["kind"], string> = {
  trigger: "trigger",
  think: "think",
  tool: "read",
  act: "act",
  answer: "answer",
  learn: "learn",
  error: "error",
  skip: "skip",
};

/** Usage of today's budget, e.g. "$0.41 of $3". */
export function budgetText(b: JState["budget"]): string {
  return `$${(b.spent ?? 0).toFixed(2)} of $${b.limit.toFixed(b.limit % 1 ? 2 : 0)}`;
}

export function budgetPct(b: JState["budget"]): number {
  if (!b.limit) return 100;
  return Math.max(0, Math.min(100, ((b.spent ?? 0) / b.limit) * 100));
}

/** "claude-sonnet-5-5" -> "Sonnet 5.5". */
export function modelName(m: string): string {
  const x = /claude-([a-z]+)-(\d+)(?:-(\d+))?/.exec(m);
  if (!x) return m;
  const fam = (x[1] ?? "").charAt(0).toUpperCase() + (x[1] ?? "").slice(1);
  return `${fam} ${x[2]}${x[3] ? "." + x[3] : ""}`;
}

/** Add newer steps to the feed (no duplicates), keep the last `max`. */
/** The feed shows the latest at the top. */
export function newestFirst<T extends { id: number }>(steps: T[]): T[] {
  return [...steps].sort((a, b) => b.id - a.id);
}

/** What a key does in the ask box: Enter sends, Shift+Enter (or typing with an IME) does not. */
export function askKey(key: string, shift: boolean, composing: boolean): "send" | "type" {
  return key === "Enter" && !shift && !composing ? "send" : "type";
}

export function mergeSteps(old: JStep[], add: JStep[], max = 300): JStep[] {
  const seen = new Set(old.map((s) => s.id));
  const out = [...old, ...add.filter((s) => !seen.has(s.id))].sort((a, b) => a.id - b.id);
  return out.slice(-max);
}

/** Split an answer into lines with **bold** parts, for safe rendering (no HTML). */
export function answerParts(text: string): { bold: boolean; text: string }[][] {
  return text.split("\n").map((line) =>
    line
      .split(/(\*\*[^*]+\*\*)/)
      .filter(Boolean)
      .map((p) =>
        p.startsWith("**") && p.endsWith("**") && p.length > 4
          ? { bold: true, text: p.slice(2, -2) }
          : { bold: false, text: p },
      ),
  );
}

export function rText(r: number | null): string {
  if (r === null || r === undefined) return "-";
  return `${r >= 0 ? "+" : ""}${r.toFixed(2)}R`;
}

/** "14:02:07": the feed's compact local time. */
export function clock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** A UTC "HH:MM" as India time, e.g. "03:00" -> "08:30 IST". */
export function istTime(utc: string): string {
  const [h = NaN, m = NaN] = utc.split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return utc;
  const t = (h * 60 + m + 330) % 1440;
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")} IST`;
}

/** How a memory stands against real trades: "checked: 14 of 18 trades agreed". */
export function evidence(m: JMemory, rule = 20): string {
  if (!m.check) return "";
  const n = m.samples ?? 0;
  if (n === 0) return "checked nightly; no matching trades yet";
  const s = `${m.agree ?? 0} of ${n} trades agreed`;
  return m.kind === "rule" ? `${s} (a proven rule)` : n < rule ? `${s}; a rule after ${rule}+` : s;
}

/** The change a feed step made, if it can still be undone (it is in the latest changes). */
export function undoable(step: JStep, changes: JChange[] | undefined): JChange | null {
  const id = step.detail?.change;
  if (typeof id !== "number") return null;
  const c = (changes ?? []).find((x) => x.id === id);
  return c && !c.undone_at ? c : null;
}

/** What the owner is asked to do: approving a go-live or more live risk asks for a code. */
export function approveText(p: JProposal): string {
  return p.kind === "resume" ? "Approve" : "Approve (asks for your code)";
}

/** "waiting · 23 h left", "approved by user:vijay", ... */
export function proposalState(p: JProposal, now = Date.now()): string {
  if (p.status === "pending") {
    const h = Math.max(0, Math.round((Date.parse(p.expires_at) - now) / 3_600_000));
    return `waiting for you · ${h} h left`;
  }
  const who = p.decided_by ? ` by ${p.decided_by.replace(/^user:/, "")}` : "";
  return p.status === "failed" ? `failed: ${p.result ?? ""}` : `${p.status}${who}`;
}

/** "Neutral 62", "Risk-on 84", "Regime: needs more history". */
export function regimeText(r: JDeskSymbol["regime"]): string {
  if (r.score === null) return `Regime: needs more history (${r.days} days)`;
  const z = { RISK_ON: "Risk-on", NEUTRAL: "Neutral", RISK_OFF: "Risk-off" }[r.zone] ?? r.zone;
  return `${z} ${Math.round(r.score)}`;
}

/** "Can trade", "Cooldown to 21:30", "Halted to 00:00" (UTC shown as local time). */
export function circuitText(c: JDeskSymbol["circuit"]): string {
  if (c.state === "TRADING_ALLOWED") return "Can trade";
  const until = c.rules.map((r) => Date.parse(r.until)).reduce((a, b) => Math.max(a, b), 0);
  const t = until ? new Date(until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  return `${c.state === "HALTED" ? "Halted" : "Cooldown"}${t ? ` to ${t}` : ""}`;
}

// ---- the neural view: which nodes a step lights up (pure, so it can be tested)
export type Sense = "owner" | "trades" | "danger" | "chart" | "schedule";
export const SENSES: { id: Sense; label: string; about: string }[] = [
  { id: "owner", label: "You", about: "Your questions: the screen, voice, Mattermost /jarvis" },
  { id: "trades", label: "Trades", about: "A trade opens (second opinion) or loses; losing streaks" },
  { id: "danger", label: "Danger", about: "Kill switch, liquidation risk, failed orders, a service down" },
  { id: "chart", label: "Chart watch", about: "Fast moves, strong key levels, regime changes, big news" },
  { id: "schedule", label: "Schedule", about: "Morning plan 08:30 and evening report 23:30 IST" },
];
export type Output = "answer" | "memory" | "changes" | "needs";
export const OUTPUTS: { id: Output; label: string; about: string }[] = [
  { id: "answer", label: "Answer", about: "Its answer: on this screen, read aloud, posted to Mattermost" },
  { id: "memory", label: "Memory", about: "Patterns, mistakes and rules it learns from trades" },
  { id: "changes", label: "Changes", about: "What it changed (paper books, holds, pauses), each with undo" },
  { id: "needs", label: "Needs you", about: "Cards only you can approve (go live, more live risk)" },
];

/** The sense a trigger step came in through. */
export function senseOf(s: JStep): Sense {
  const d = s.detail ?? {};
  if (d.origin === "owner") return "owner";
  if (d.origin === "schedule") return "schedule";
  const k = String(d.kind ?? "");
  if (k.startsWith("danger_") || k.startsWith("ops_")) return "danger";
  if (k.startsWith("chart_") || k.startsWith("market_")) return "chart";
  return "trades";
}

export type Hop = { kind: "sense"; id: Sense } | { kind: "h1" } | { kind: "h2" } | { kind: "core" } | { kind: "tool"; name: string } | { kind: "out"; id: Output };
export interface Route {
  hops: Hop[];
  tone: "sense" | "read" | "safe" | "paper" | "trade" | "propose" | "answer" | "learn" | "error" | "skip" | "think";
}

/** The path a step's pulse takes through the network. */
export function routeOf(s: JStep, skipSense: Sense = "trades"): Route {
  const core: Hop = { kind: "core" };
  const d = s.detail ?? {};
  const tool = typeof d.tool === "string" ? d.tool : null;
  switch (s.kind) {
    case "trigger":
      return { hops: [{ kind: "sense", id: senseOf(s) }, { kind: "h1" }, { kind: "h2" }, core], tone: "sense" };
    case "skip":
      return { hops: [{ kind: "sense", id: s.task_id === null ? skipSense : senseOf(s) }, { kind: "h1" }], tone: "skip" };
    case "tool":
      return tool ? { hops: [core, { kind: "tool", name: tool }, core], tone: "read" } : { hops: [core], tone: "think" };
    case "act": {
      const tier = String(d.tier ?? "safe");
      const tone = tier === "paper" || tier === "trade" || tier === "propose" ? tier : "safe";
      const out: Hop[] = tier === "propose" ? [{ kind: "out", id: "needs" }] : d.change ? [{ kind: "out", id: "changes" }] : [];
      return { hops: [core, ...(tool ? [{ kind: "tool", name: tool } as Hop] : []), core, ...out], tone };
    }
    case "answer":
      return { hops: [core, { kind: "out", id: "answer" }], tone: "answer" };
    case "learn":
      return { hops: [core, { kind: "out", id: "memory" }], tone: "learn" };
    case "error":
      return { hops: [core], tone: "error" };
    default:
      return { hops: [core], tone: "think" };
  }
}

/** How often each tool was used in these steps (the view makes busy tools bigger). */
export function toolHeat(steps: JStep[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const s of steps) {
    const t = s.detail?.tool;
    if ((s.kind === "tool" || s.kind === "act") && typeof t === "string") out[t] = (out[t] ?? 0) + 1;
  }
  return out;
}

// ---- Jarvis's own paper book (stage 1 of trading: earn a record)
export interface JBookTrade {
  id: number;
  symbol: string;
  side: string;
  entry: number;
  stop: number;
  target: number;
  opened_at: string;
  closed_at: string | null;
  result: string | null;
  r: number | null;
  setup: string | null;
  reason: string | null;
  mode?: "paper" | "live";
}
export interface JBookLive {
  risk_usd: number;
  max_day: number;
  trades: number;
  total_r: number;
  win_rate: number | null;
  pnl_usd: number;
  recent: JBookTrade[];
  demoted_at: string | null;
  demote_reason: string | null;
}
export interface JBook {
  mode?: "off" | "paper" | "live";
  live?: JBookLive;
  ready: boolean;
  checks: { name: string; text: string; ok: boolean }[];
  trades: number;
  avg_r: number | null;
  total_r: number;
  win_rate: number | null;
  pf: number | null;
  by_setup: { setup: string; trades: number; total_r: number }[];
  open: JBookTrade[];
  recent: JBookTrade[];
  verdicts: { agree: number; agree_right: number; disagree: number; disagree_right: number; accuracy: number | null; text: string };
}

/** The headline of its record, e.g. "12 trades · +3.4R · 58% won · PF 1.62". */
export function bookLine(b: JBook): string {
  if (!b.trades) return b.open.length ? "First trade open: no closed trades yet" : "No trades yet";
  const win = b.win_rate !== null ? ` · ${Math.round(b.win_rate * 100)}% won` : "";
  const pf = b.pf !== null ? ` · PF ${b.pf.toFixed(2)}` : "";
  return `${b.trades} trade${b.trades === 1 ? "" : "s"} · ${b.total_r >= 0 ? "+" : ""}${b.total_r.toFixed(2)}R${win}${pf}`;
}

/** How far it is from the live bar: "4 of 6 checks pass". */
export function readyLine(b: JBook): string {
  const ok = b.checks.filter((c) => c.ok).length;
  return b.ready ? "Every readiness check passes: it may ask you to go live" : `${ok} of ${b.checks.length} readiness checks pass`;
}

/** Its live results, e.g. "LIVE · 3 trades · +1.20R · +$2.40" (null when it never went live). */
export function liveLine(b: JBook): string | null {
  const l = b.live;
  if (!l || (!l.trades && b.mode !== "live")) return null;
  if (!l.trades) return `LIVE · no closed trades yet · $${l.risk_usd} a trade, ${l.max_day} a day`;
  const r = `${l.total_r >= 0 ? "+" : ""}${l.total_r.toFixed(2)}R`;
  const usd = `${l.pnl_usd >= 0 ? "+" : "-"}$${Math.abs(l.pnl_usd).toFixed(2)}`;
  return `LIVE · ${l.trades} trade${l.trades === 1 ? "" : "s"} · ${r} · ${usd}`;
}

export const SETUP_LABEL: Record<string, string> = {
  key_level_bounce: "key level bounce",
  key_level_break: "key level break",
  trend_pullback: "trend pullback",
  range: "range",
  momentum: "momentum",
  reversal: "reversal",
  other: "other",
};

// ---- the backtest lab (engine/jarvis/lab.py) -------------------------------------------

export type JLabVerdict = "promising" | "not proven" | "too few trades" | "losing" | "no data";

export interface JLabRow {
  strategy: string;
  label: string;
  symbol: string;
  trades: number;
  avg_r: number | null;
  win_rate: number | null;
  pf: number | null;
  total_r: number;
  max_dd_r: number;
  h1: number;
  h2: number;
  verdict: JLabVerdict;
}

export interface JLabRun {
  id: number;
  status: "queued" | "running" | "done" | "failed";
  source: "bybit" | "delta";
  days: number;
  symbols: string[];
  created_at: string;
  created_by: string;
  finished_at: string | null;
  summary: string | null;
  error: string | null;
  rows?: JLabRow[];
}

export interface JLab {
  latest: JLabRun | null;
  earlier: JLabRun[];
  sources: string[];
  default_days: Record<string, number>;
  max_days: Record<string, number>;
}

/** "2 years" / "90 days". */
export function labPeriod(days: number): string {
  return days >= 730 ? `${days / 365} years` : `${days} days`;
}

/** "#4 · 2 years of Bybit history · BTCUSD, XAUTUSD". */
export function labTitle(r: JLabRun): string {
  const where = r.source === "bybit" ? "Bybit history" : "Delta's candles";
  return `#${r.id} · ${labPeriod(r.days)} of ${where} · ${r.symbols.join(", ")}`;
}

/** CSS tone of a verdict. */
export function labTone(v: JLabVerdict): "pos" | "neg" | "muted" | "" {
  if (v === "promising") return "pos";
  if (v === "losing") return "neg";
  return v === "not proven" ? "" : "muted";
}

/** Periods offered for a source (up to its maximum). */
export function labPeriods(source: string, max: number): number[] {
  const all = source === "bybit" ? [90, 180, 365, 730, 1095] : [30, 90, 180, 365, 730];
  return all.filter((d) => d <= max);
}

// ---- the deploy flow (engine/jarvis/codeflow.py) ---------------------------------------

export type JCodeStatus =
  | "proposed"
  | "sent"
  | "pr"
  | "ready"
  | "ci_failed"
  | "merged"
  | "deploying"
  | "deployed"
  | "deploy_failed"
  | "rejected"
  | "cancelled"
  | "failed"
  | "built";

export interface JCodeChange {
  id: number;
  created_at: string;
  updated_at: string;
  created_by: string;
  title: string;
  request: string;
  acceptance: string | null;
  status: JCodeStatus;
  message: string | null;
  issue: number | null;
  pr: number | null;
  ci: string | null;
  files: { file: string; additions: number; deletions: number }[];
  when_flat: boolean;
  issue_url: string | null;
  pr_url: string | null;
}

export interface JCode {
  configured: boolean;
  repo: string | null;
  changes: JCodeChange[];
}

/** Where a change is, in plain words. */
export function codeStage(s: JCodeStatus): string {
  return {
    proposed: "waiting for you",
    sent: "Claude Code is writing it",
    pr: "testing (CI)",
    ready: "tests passed: ready to merge",
    ci_failed: "tests failed",
    merged: "merged: deploys after CI on main",
    deploying: "deploying",
    deployed: "running on the server",
    deploy_failed: "not deployed",
    rejected: "rejected",
    cancelled: "cancelled",
    failed: "not made",
    built: "already built (by a Claude session)",
  }[s];
}

/** CSS tone of a stage. */
export function codeTone(s: JCodeStatus): "pos" | "neg" | "muted" | "" {
  if (s === "ready" || s === "deployed" || s === "built") return "pos";
  if (s === "ci_failed" || s === "deploy_failed" || s === "failed") return "neg";
  return s === "rejected" || s === "cancelled" ? "muted" : "";
}

/** Changes still moving (shown first); the rest are history. */
export function codeOpen(s: JCodeStatus): boolean {
  return ["proposed", "sent", "pr", "ready", "ci_failed", "merged", "deploying"].includes(s);
}

// ---- page tabs ----------------------------------------------------------------------------

export const JV_TABS = [
  { id: "live", label: "Live" },
  { id: "activity", label: "Activity" },
  { id: "needs", label: "Needs you" },
  { id: "books", label: "Books" },
  { id: "lab", label: "Lab" },
  { id: "code", label: "Code" },
] as const;

export type JTab = (typeof JV_TABS)[number]["id"];
export const JV_TAB_KEY = "jv-tab";

/** The tab to open: the link's #hash first, then the last one used, else Live. */
export function jvTab(hash: string, stored: string | null): JTab {
  const ids = JV_TABS.map((t) => t.id as string);
  const h = hash.replace(/^#/, "");
  if (ids.includes(h)) return h as JTab;
  return stored && ids.includes(stored) ? (stored as JTab) : "live";
}

/** Changes waiting for the owner (drafts to send, tested ones to merge). */
export function codeWaiting(changes: { status: JCodeStatus }[]): number {
  return changes.filter((c) => c.status === "proposed" || c.status === "ready").length;
}
