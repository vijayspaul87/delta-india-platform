import { fmtPx } from "./obSignals";

/** GET /market/confirm (engine/analysis/confirm.py): the paper test beside the STRONG alerts. */
export interface ConfirmBoard {
  symbol: string;
  settings: { rsi: number; candles: number };
  watch: {
    side: "buy" | "sell";
    state: "watch" | "open" | "closed" | "cancelled";
    time: number;
    price: number;
    stop: number;
    seen: number;
    candles: number;
    entry: number | null;
    new_stop: number | null;
    r: number | null;
    note: string;
  } | null;
  record: { watched: number; cancelled: number; closed: number; r: number; strong_closed: number; strong_r: number };
}

/** The line in the top box; null when there is nothing to say. */
export function confirmLine(b: ConfirmBoard | undefined): string | null {
  const w = b?.watch;
  if (!w) return null;
  const word = w.side === "buy" ? "BUY" : "SELL";
  if (w.state === "watch") return `Watching ${fmtPx(w.price)} (${word}, candle ${w.seen} of ${w.candles})`;
  if (w.state === "open") return `${word} confirmed ${fmtPx(w.entry ?? 0)} · stop ${fmtPx(w.new_stop ?? 0)}`;
  if (w.state === "cancelled") return `${word} ${fmtPx(w.price)} cancelled: ${w.note}`;
  return `${word} ended ${(w.r ?? 0) >= 0 ? "+" : "−"}${Math.abs(w.r ?? 0).toFixed(2)}R`;
}

/** Both signals on the same STRONG alerts. */
export function confirmRecord(r: ConfirmBoard["record"]): string {
  const sum = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(1)}R`;
  return `${r.watched} watched, ${r.cancelled} cancelled. With confirmation: ${r.closed} finished, ${sum(r.r)}. STRONG alone: ${r.strong_closed} finished, ${sum(r.strong_r)}.`;
}

/** What the two fields may hold, as the server checks it. */
export const okConfirm = (rsi: number, candles: number) =>
  rsi >= 50 && rsi <= 80 && Number.isInteger(candles) && candles >= 5 && candles <= 200;
