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

export interface JState {
  on: boolean;
  running: boolean;
  now: { state?: string; task?: number; title?: string; tool?: string; round?: number } | null;
  budget: { spent: number | null; limit: number };
  today: { thoughts: number; asked: number; actions: number };
  models: { fast: string; deep: string };
  tasks: JTask[];
  memory: {
    counts: Record<string, number>;
    latest: { id: number; kind: string; symbol: string | null; text: string; confidence: number | null }[];
  };
  market: { symbol: string; price: number | null; book: string | null; paused: boolean; today_r: number | null; open: number }[];
  agents: { name: string; up: boolean }[];
  kill: boolean;
  tools: { name: string; tier: string; about: string }[];
}

export type Mood = "off" | "watching" | "thinking" | "acting" | "alert";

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
