import { fmtPx } from "./obSignals";

/** GET /market/trade-box (engine/analysis/tradebox.py): the running STRONG or PROBABLE trade. */
export interface TradeBox {
  kind: "strong" | "calm" | "probable";
  side: "buy" | "sell";
  time: number;
  entry: number;
  stop0: number;
  stop: number;
  target: number | null;
  trail_from: number | null;
  /** the 4h trend has turned against this STRONG trade (engine/analysis/trendturn.py) */
  turned?: boolean;
  /** a new entry into this running trade, for who missed it (engine/analysis/secondchance.py) */
  again?: { time: number; entry: number; stop: number } | null;
}

const AGAIN_S = 4 * 3600;

/** The second chance while it is news (4 h) and its stop is not hit: the line in the top box. */
export function secondChance(box: TradeBox | null | undefined, price: number | null, now: number): string | null {
  const a = box?.again;
  if (!box || !a || box.turned || price === null || now - a.time > AGAIN_S) return null;
  const d = box.side === "buy" ? 1 : -1;
  if ((price - a.stop) * d <= 0) return null;
  return `Second chance: ${d > 0 ? "BUY" : "SELL"} near ${fmtPx(a.entry)} · stop ${fmtPx(a.stop)}`;
}

export const BOX_GREEN = "#16a34a";
export const BOX_RED = "#dc2626";
const BLUE = "#2563eb";

export interface BoxShape {
  from: number;
  up: boolean;
  zones: { a: number; b: number; good: boolean }[];
  levels: { price: number; text: string; short: string; color: string }[];
}

const NAME = { strong: "⚡ STRONG", calm: "💎 STRONG", probable: "★ PROBABLE" } as const;

/** What to draw: green = what it can make (or already keeps), red = what it can lose. */
export function boxShape(b: TradeBox): BoxShape {
  const up = b.side === "buy";
  const d = up ? 1 : -1;
  const kept = (b.stop - b.entry) * d; // over 0: the stop has moved past the entry
  const zones: BoxShape["zones"] = [];
  const levels: BoxShape["levels"] = [
    {
      price: b.entry,
      text: `${NAME[b.kind]} ${up ? "BUY" : "SELL"} ${fmtPx(b.entry)}`,
      short: `${up ? "BUY" : "SELL"} ${fmtPx(b.entry)}`,
      color: BLUE,
    },
  ];
  if (kept !== 0) zones.push({ a: b.entry, b: b.stop, good: kept > 0 });
  levels.push({
    price: b.stop,
    text:
      kept > 0
        ? `Stop ${fmtPx(b.stop)} · keeps ${fmtPx(kept)} points`
        : `Stop ${fmtPx(b.stop)} · lose ${fmtPx(-kept)} points`,
    short: `Stop ${fmtPx(b.stop)} (${kept > 0 ? "+" : "−"}${fmtPx(Math.abs(kept))})`,
    color: kept > 0 ? BOX_GREEN : BOX_RED,
  });
  if (b.target !== null) {
    zones.push({ a: b.entry, b: b.target, good: true });
    levels.push({
      price: b.target,
      text: `Target ${fmtPx(b.target)} · make ${fmtPx((b.target - b.entry) * d)} points`,
      short: `Target ${fmtPx(b.target)} (+${fmtPx((b.target - b.entry) * d)})`,
      color: BOX_GREEN,
    });
  } else if (b.stop === b.stop0 && b.trail_from !== null) {
    // the stop has not moved yet: green up to where it starts to follow the price
    zones.push({ a: b.entry, b: b.trail_from, good: true });
    levels.push({
      price: b.trail_from,
      text: `No target · stop follows from ${fmtPx(b.trail_from)}`,
      short: `Follows ${fmtPx(b.trail_from)}`,
      color: BOX_GREEN,
    });
  }
  return { from: b.time, up, zones, levels };
}

/** The one answer at the top of the chart: the running trade, else WAIT. The same trade as the box
 * and the alerts, so nothing on the chart says the opposite. `box` undefined: not loaded yet. */
export function headline(
  box: TradeBox | null | undefined,
  price: number | null,
): { call: "BUY" | "SELL" | "WAIT" | null; text: string; late: string | null; turned?: string } {
  if (box === undefined) return { call: null, text: "signal not loaded yet", late: null };
  if (box === null) return { call: "WAIT", text: "no STRONG or PROBABLE trade now", late: null };
  const d = box.side === "buy" ? 1 : -1;
  const call = d > 0 ? "BUY" : "SELL";
  const text = `${NAME[box.kind]} from ${fmtPx(box.entry)}, running`;
  const turned = box.turned
    ? { turned: `4h trend turned ${d > 0 ? "down" : "up"}: don't start a new ${call}` }
    : {};
  if (price === null) return { call, text, late: null, ...turned };
  const made = (price - box.entry) * d;
  const risk = (price - box.stop) * d; // what joining at this price would risk
  const late = risk > 1.25 * Math.abs(box.entry - box.stop0);
  return {
    call,
    text: `${text} ${made >= 0 ? "+" : "−"}${fmtPx(Math.abs(made))} points`,
    late: late ? `Late to start now: its stop is ${fmtPx(risk)} points away` : null,
    ...turned,
  };
}
