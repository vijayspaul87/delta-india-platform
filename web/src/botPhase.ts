/** engine/analysis/botjourney.py */
export type Phase = "off" | "trade" | "check" | "improve" | "prove";

export interface Result {
  trades: number;
  avg_r: number | null;
}

export interface Change {
  ts: string;
  kind: "tuned" | "saved" | "state";
  scope: "paper" | "live" | "";
  who: string;
  title: string;
  why: string;
  log_id?: number;
  undone: boolean;
  undone_by?: string | null;
  can_undo?: boolean;
  before?: Result;
  since?: Result;
  helped?: "early" | "better" | "worse" | "same";
}

export interface BotPhase {
  strategy: string;
  name: string;
  phase: Phase;
  done: number;
  need: number;
  live: boolean;
  tuned: boolean;
  paper: Result;
  last_check: { ts: string; verdict: string; note: string } | null;
  checks_30d: number;
  changes: number;
  last_change: string | null;
  proof: { what: string; trades: number; need: number; avg_r: number | null } | null;
  card: { id: number; title: string } | null;
  history: Change[];
}

export interface Journey {
  bots: BotPhase[];
  enough: number;
  nights_30d: number;
  tuned_30d: number;
  by_hand_30d: number;
  live_30d: number;
}

export const STEPS = [
  ["trade", "Trade"],
  ["check", "Check"],
  ["improve", "Improve"],
  ["prove", "Prove"],
] as const;

/** Where the dot sits on the ring, 0 to 1 clockwise from the top; null when the bot is off. */
export function dotAt(b: Pick<BotPhase, "phase" | "done" | "need">): number | null {
  const i = STEPS.findIndex(([p]) => p === b.phase);
  if (i < 0) return null;
  // never onto the next phase's mark: only the records move it there
  const part = b.need > 0 ? Math.min(b.done / b.need, 1) : 0;
  return (i + part * 0.85) / 4;
}

/** One line on where the bot is now. */
export function nowLine(b: BotPhase): string {
  if (b.phase === "off") return "Switched off";
  if (b.card) return "Waiting for your OK";
  if (b.phase === "check") return "Being tested right now";
  if (b.phase === "improve") return "A paper setting just changed";
  if (b.phase === "prove") return `Proving its paper setting: ${b.done} of ${b.need} trades`;
  if (b.live) return "Trading live";
  return b.done >= b.need ? `Trading on paper: ${b.done} trades` : `Collecting paper trades: ${b.done} of ${b.need}`;
}
