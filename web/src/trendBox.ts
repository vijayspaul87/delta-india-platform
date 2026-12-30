import type { Pattern } from "./patterns";

export type Way = "up" | "down" | "mixed";

/** What the trend box says: the slow trend, the last candles, and what the two mean together. */
export interface TrendWords {
  big: Way | null; // null: too few candles to say
  pct: number; // of the side it leans to
  span: string; // how far back the slow trend looks
  now: Way;
  read: "BUY" | "SELL" | "WAIT";
  why: string;
}

/** "about 2 days", "about 14 hours" */
export function spanWords(minutes: number): string {
  const days = minutes / 1440;
  const n = days >= 1.5 ? Math.round(days) : Math.max(1, Math.round(minutes / 60));
  const unit = days >= 1.5 ? "day" : "hour";
  return `about ${n} ${unit}${n === 1 ? "" : "s"}`;
}

/** `posterior`: the Bayesian score (0 down, 1 up); `now`: price against its EMA 20 and 74. */
export function trendWords(
  posterior: number,
  now: Way,
  o: { bars: number; minutes: number; enough: boolean },
): TrendWords {
  const big: Way | null = !o.enough
    ? null
    : posterior > 0.55
      ? "up"
      : posterior < 0.45
        ? "down"
        : "mixed";
  const base = {
    big,
    pct: Math.round(Math.max(posterior, 1 - posterior) * 100),
    span: spanWords(o.bars * o.minutes),
    now,
  };
  if (big === null) return { ...base, read: "WAIT", why: "too few candles for the big trend" };
  if (big === "mixed" || now === "mixed") return { ...base, read: "WAIT", why: "no clear trend" };
  if (big !== now) return { ...base, read: "WAIT", why: "big and short trend disagree" };
  return big === "up"
    ? { ...base, read: "BUY", why: "both trends are up" }
    : { ...base, read: "SELL", why: "both trends are down" };
}

/** A pattern as advice: what it suggests now, or that it is over and to be ignored. */
export function patternWords(p: Pick<Pattern, "side" | "status">, level: string): string {
  const side = p.side === "buy" ? "BUY" : "SELL";
  return {
    forming: `wait: ${side} only after a close ${p.side === "buy" ? "above" : "below"} ${level}`,
    running: `suggests ${side}`,
    target: "reached its target, done",
    stop: "failed, ignore it",
    over: "ended, ignore it",
  }[p.status];
}
