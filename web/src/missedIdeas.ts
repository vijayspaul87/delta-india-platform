/** What the ideas nobody took would have made (engine/analysis/ideareplay.py). */
import type { Dec } from "./api";

export interface Would {
  outcome: "target" | "stop" | "time" | "open" | "no_data";
  r: number | null; // after fees
  best_r: number | null; // the furthest it went the idea's way
  pnl_usd: Dec | null;
  exit_price: Dec | null;
  exit_at: string | null;
  // the same idea with the stop 4x as far away, a quarter of the size, and a trailing exit
  room?: { outcome: "stop" | "trail" | "time" | "open" | "no_data"; r: number; pnl_usd: Dec } | null;
}
/** The same ideas both ways; running ones at the price now. */
export interface Room {
  ideas: number;
  running: number;
  won: number;
  total_r: number;
  pnl_usd: number;
  tight_r: number;
  tight_usd: number;
}
export interface MissedGroup {
  key: string;
  label: string;
  ideas: number;
  closed: number;
  open: number;
  target: number;
  stop: number;
  won: number;
  total_r: number;
  avg_r: number | null;
  pnl_usd: number;
  verdict: "early" | "paid" | "lost" | "even";
  gave_back: number; // stopped after being 1R or more ahead
  room: Room;
}
export interface Missed {
  days: number;
  min_ideas: number;
  hold_hours: number;
  total: MissedGroup;
  groups: MissedGroup[];
  one_at_a_time: { trades: number; total_r: number; pnl_usd: number };
}

export const VERDICT: Record<MissedGroup["verdict"], [string, string]> = {
  early: ["", "too early"],
  paid: ["ok", "would have paid"],
  lost: ["critical", "good to skip"],
  even: ["", "about even"],
};

export const WOULD: Record<Would["outcome"], [string, string]> = {
  target: ["ok", "would hit target"],
  stop: ["critical", "would be stopped"],
  time: ["", "closed after 48 h"],
  open: ["info", "still running"],
  no_data: ["", "no price data"],
};

export const rText = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}R`;

/** One plain line on top of the table. */
export function headline(m: Missed): string {
  const t = m.total;
  if (!t.ideas) return `No missed ideas in the last ${m.days} days.`;
  if (!t.closed) return `${t.ideas} missed ideas, none finished yet.`;
  return `${t.closed} of ${t.ideas} missed ideas have finished: ${t.target} would have hit the target, ${t.stop} the stop.`;
}

/** The idea types (not the trend rows) that made and lost the most dollars; worst only when it is another one. */
export function bestAndWorst(m?: Missed): { best?: MissedGroup; worst?: MissedGroup } {
  const g = (m?.groups ?? [])
    .filter((x) => x.closed > 0 && !["with_trend", "against_trend", "confluence_strong"].includes(x.key))
    .sort((a, b) => b.pnl_usd - a.pnl_usd);
  return { best: g[0], worst: g.length > 1 ? g[g.length - 1] : undefined };
}
