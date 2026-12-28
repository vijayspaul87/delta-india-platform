import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import type { Drawing } from "./indicator/drawings";
import { fmtPx, type PxLine } from "./obSignals";

/** GET /market/patterns (engine/analysis/chartpatterns.py): major reversal patterns. */
export interface Pattern {
  kind: string;
  name: string;
  side: "buy" | "sell";
  /** forming: waits for a close through the neckline; running: complete, no result yet */
  status: "forming" | "running" | "target" | "stop" | "over";
  time: number;
  entry: number | null;
  /** the neckline (a wedge: its line) at `time` */
  level: number;
  stop: number;
  target: number;
  points: { t: number; p: number }[];
  neck: { t: number; p: number }[];
  wedge: boolean;
  end_time: number | null;
  record: { n: number; hit: number; r: number; chance: number } | null;
}
export interface PatternBoard {
  symbol: string;
  minutes: number;
  patterns: Pattern[];
}

export const PATTERN_PREFIX = "auto-pat-";
const SHOWN = 3; // on a chart at once: the newest ones that do not lie over each other
const UP = "#16a34a";
const DOWN = "#dc2626";
const OLD = "#9ca3af"; // failed, or ended without a result
const colour = (p: Pattern) =>
  p.status === "stop" || p.status === "over" ? OLD : p.side === "buy" ? UP : DOWN;

/** The newest patterns, one in a place: a shape inside or over a newer one is left out. */
export function pickPatterns(all: Pattern[], n = SHOWN): Pattern[] {
  const out: Pattern[] = [];
  for (const p of [...all].sort((a, b) => b.time - a.time)) {
    const from = p.points[0]!.t;
    if (out.some((q) => from < q.time && q.points[0]!.t < p.time)) continue;
    out.push(p);
    if (out.length === n) break;
  }
  return out.reverse();
}

/** The shape as lines: through its turning points to the break, and the dashed neckline. A wedge
 * is its two lines. */
export function patternDrawings(list: Pattern[]): Drawing[] {
  return list.flatMap((p) => {
    const id = `${PATTERN_PREFIX}${p.kind}-${p.points[0]!.t}`;
    const color = colour(p);
    const seg = (n: string, a: Drawing["a"], b: Drawing["a"], dashed = false): Drawing => ({
      id: `${id}-${n}`,
      kind: "trend",
      a,
      b,
      color,
      dashed,
    });
    const neck = seg("neck", p.neck[0]!, p.neck[1]!, !p.wedge);
    if (p.wedge) {
      const onNeck = (x: { t: number; p: number }) =>
        x.t === p.neck[0]!.t && x.p === p.neck[0]!.p;
      // the other side's two points: the ones on the first line's opposite side
      const i = p.points.findIndex(onNeck);
      const other = p.points.filter((_, k) => k % 2 !== i % 2);
      return [neck, seg("side", other[0]!, other[1]!)];
    }
    const pts = [...p.points, { t: p.time, p: p.entry ?? p.level }];
    return [
      ...pts.slice(1).map((b, k) => seg(String(k), pts[k]!, b, p.status === "forming" && k === pts.length - 2)),
      neck,
    ];
  });
}

const SHORT: Record<string, string> = {
  double_top: "M DOUBLE TOP",
  double_bottom: "W DOUBLE BOTTOM",
  triple_top: "TRIPLE TOP",
  triple_bottom: "TRIPLE BOTTOM",
  head_shoulders: "HEAD & SHOULDERS",
  inverse_head_shoulders: "INVERSE H&S",
  rising_wedge: "RISING WEDGE",
  falling_wedge: "FALLING WEDGE",
};
const END: Record<Pattern["status"], string> = {
  forming: " forming?",
  running: "",
  target: " ✓ target",
  stop: " ✗ failed",
  over: " · no result",
};

/** The past record, short enough for a chart label: what this shape made on average, after fees. */
export function pastWords(p: Pattern): string {
  const r = p.record;
  if (!r || r.n < 20) return "too few before";
  return `before: ${r.r >= 0 ? "+" : "−"}${Math.abs(r.r).toFixed(2)}R avg`;
}

export function patternMarkers(list: Pattern[]): SeriesMarker<Time>[] {
  return list.map((p) => {
    const forming = p.status === "forming";
    return {
      // forming: at its first top / bottom, so the name is not cut at the right edge
      time: (forming ? p.points[p.wedge ? 0 : 1]!.t : p.time) as UTCTimestamp,
      // on the far side of the break, clear of the shape's own lines
      position: (p.side === "buy") === forming ? "belowBar" : "aboveBar",
      shape: "circle",
      color: colour(p),
      text: `${p.side === "buy" ? "↑" : "↓"} ${SHORT[p.kind] ?? p.name}${END[p.status]}${p.status === "running" ? ` (${pastWords(p)})` : ""}`,
    };
  });
}

/** Levels of the newest one that has no result yet: the neckline to break while it forms, then
 * its target and where it is wrong. */
export function patternLines(list: Pattern[]): PxLine[] {
  const p = [...list].reverse().find((x) => x.status === "forming" || x.status === "running");
  if (!p) return [];
  const color = colour(p);
  if (p.status === "forming")
    return [{ price: p.level, title: `needs a close ${p.side === "buy" ? "above" : "below"} ${fmtPx(p.level)}`, color, dotted: true }];
  return [
    { price: p.target, title: "pattern target", color, dotted: true },
    { price: p.stop, title: "pattern wrong", color: OLD, dotted: true },
  ];
}

const WHEN = (t: number) =>
  new Date(t * 1000).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).replace(",", "");
const NOW: Record<Pattern["status"], string> = {
  forming: "forming",
  running: "complete, running",
  target: "✓ target",
  stop: "✗ failed",
  over: "ended, no result",
};

/** The newest pattern in words, so a chart without one in view still says what was found. */
export function patternNote(all: Pattern[], res: string): { text: string; time: number | null } {
  const p = [...all].sort((a, b) => b.time - a.time)[0];
  if (!p) return { text: `Patterns ${res}: none lately`, time: null };
  const way = p.side === "buy" ? "↑" : "↓";
  return { text: `${res}: ${way} ${p.name} ${NOW[p.status]} · ${WHEN(p.time)}`, time: p.time };
}
