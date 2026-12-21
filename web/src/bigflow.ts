import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { bucketStart } from "./chartTime";
import { type PxLine } from "./obSignals";

/** GET /market/bigflow (engine/analysis/bigflow.py): where the big buyers and sellers are. */
export interface BigTrade {
  time: number;
  /** the aggressor: "buy" = a big market buy took the offers */
  side: "buy" | "sell";
  size: number;
  price: number;
  prints: number;
  usd: number | null;
}

export interface Wall {
  side: "buy" | "sell";
  price: number;
  size: number;
  max_size: number;
  mult: number;
  /** still in the order book now (else pulled or filled) */
  live: boolean;
  usd: number | null;
  minutes: number;
  seen: number;
  first: number;
  last: number;
}

export interface BigFlow {
  symbol: string;
  contract_value: number | null;
  hours: number;
  threshold: number;
  trades: BigTrade[];
  walls: Wall[];
}

export const BUY_COLOR = "#16a34a";
export const SELL_COLOR = "#dc2626";
/** Only the biggest few trades carry a $ label (the rest stay a bare bubble). */
export const BIG_LABELLED = 6;

/** $1.24M / $350k, or contracts when the contract value is unknown. */
export function money(usd: number | null, size: number): string {
  if (usd === null) return `${Math.round(size).toLocaleString()} ct`;
  if (usd >= 1e6) return `$${(usd / 1e6).toFixed(2)}M`;
  if (usd >= 1e3) return `$${Math.round(usd / 1e3)}k`;
  return `$${Math.round(usd)}`;
}

/** Big trades as bubbles on their bars: big buys under the bar (green), big sells over it
 * (red), bigger bubbles for bigger trades; the biggest few are labelled with their $ size. */
export function bigMarkers(
  d: BigFlow | undefined,
  chartMinutes: number,
): SeriesMarker<Time>[] {
  if (!d || d.trades.length === 0) return [];
  const worth = (t: BigTrade) => t.usd ?? t.size;
  const top = Math.max(...d.trades.map(worth));
  const labelled = new Set(
    [...d.trades].sort((a, b) => worth(b) - worth(a)).slice(0, BIG_LABELLED),
  );
  return d.trades.map((t) => {
    const buy = t.side === "buy";
    return {
      time: bucketStart(t.time, chartMinutes) as UTCTimestamp,
      position: buy ? "belowBar" : "aboveBar",
      shape: "circle",
      color: buy ? BUY_COLOR : SELL_COLOR,
      // 0.6 .. 2.4 by the trade's share of the biggest
      size: 0.6 + 1.8 * Math.sqrt(worth(t) / top),
      text: labelled.has(t) ? `${buy ? "B" : "S"} ${money(t.usd, t.size)}` : "",
    };
  });
}

/** The walls in the order book now as price lines: buy walls (support) green, sell walls
 * (resistance) red, named with their size and how long they have stood. */
export function wallLines(d: BigFlow | undefined): PxLine[] {
  if (!d) return [];
  return d.walls
    .filter((w) => w.live)
    .map((w) => ({
      price: w.price,
      color: w.side === "buy" ? BUY_COLOR : SELL_COLOR,
      title: `${w.side === "buy" ? "Buy" : "Sell"} wall ${money(w.usd, w.size)} · ${Math.round(w.minutes)}m`,
    }));
}
