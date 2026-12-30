import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { bucketStart } from "./chartTime";
import { fmtPx, type PxLine } from "./obSignals";

/** GET /market/strong-signals (engine/analysis/strongsignals.py). */
export interface StrongSignal {
  /** "calm": a STRONG idea in a calm month, its own paper bot */
  kind: "strong" | "calm";
  strategy: string;
  time: number;
  side: "buy" | "sell";
  /** WAIT: a STRONG idea that was held back */
  call: "BUY" | "SELL" | "WAIT";
  status: "open" | "closed" | "held";
  entry: number;
  stop0: number;
  /** where the stop is now */
  stop: number;
  trail_from: number;
  trail_points: number;
  exit: number | null;
  exit_time: number | null;
  r: number | null;
  why: string | null;
}
export interface StrongBoard {
  symbol: string;
  now: "BUY" | "SELL" | "WAIT";
  running: StrongSignal | null;
  month: { calm: boolean | null; now: number | null; usual: number | null; days: number };
  month_words: string;
  signals: StrongSignal[];
}

/** Each strategy's own sign, on the chart and in its alerts. */
export const SIGN = { strong: "⚡", calm: "💎" } as const;
const GREEN = "#16a34a";
const RED = "#dc2626";

/** STRONG = arrow with ⚡, calm month = square with 💎, held back = grey circle that says WAIT, and a
 * circle where the trade ended. Times are floored to the chart's bars. */
export function strongMarkers(
  signals: StrongSignal[],
  chartMinutes: number,
): SeriesMarker<Time>[] {
  const at = (t: number) => bucketStart(t, chartMinutes) as UTCTimestamp;
  return signals.flatMap((s): SeriesMarker<Time>[] => {
    const buy = s.side === "buy";
    const near = buy ? "belowBar" : "aboveBar";
    if (s.status === "held")
      return [
        {
          time: at(s.time),
          position: near,
          shape: "circle",
          color: "#9ca3af",
          text: `${SIGN[s.kind]} WAIT (${buy ? "buy" : "sell"} held back)`,
        },
      ];
    const out: SeriesMarker<Time>[] = [
      {
        time: at(s.time),
        position: near,
        shape: s.kind === "calm" ? "square" : buy ? "arrowUp" : "arrowDown",
        color: buy ? GREEN : RED,
        size: 2,
        text: `${SIGN[s.kind]} ${s.kind === "calm" ? "CALM" : "STRONG"} ${s.call} ${fmtPx(s.entry)}`,
      },
    ];
    if (s.exit !== null && s.exit_time !== null)
      out.push({
        time: at(s.exit_time),
        position: buy ? "aboveBar" : "belowBar",
        shape: "circle",
        color: (s.r ?? 0) >= 0 ? GREEN : RED,
        text: `${SIGN[s.kind]} EXIT ${fmtPx(s.exit)}${s.r === null ? "" : ` (${s.r >= 0 ? "+" : ""}${s.r.toFixed(1)}R)`}`,
      });
    return out;
  });
}

/** Entry, stop now and where the stop starts to follow, of the signal that is running. */
export function strongLines(s: StrongSignal | null | undefined): PxLine[] {
  if (!s) return [];
  const name = `${SIGN[s.kind]} ${s.call}`;
  const moved = s.side === "buy" ? s.stop > s.stop0 : s.stop < s.stop0;
  return [
    { price: s.entry, title: `${name} entry`, color: "#2563eb" },
    { price: s.stop, title: moved ? `${name} exit now` : `${name} stop`, color: RED },
    ...(moved
      ? []
      : [{ price: s.trail_from, title: `${name} stop follows from`, color: GREEN, dotted: true }]),
  ];
}
