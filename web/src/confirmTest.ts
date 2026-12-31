import type { SeriesMarker, Time, UTCTimestamp } from "lightweight-charts";
import { bucketStart } from "./chartTime";
import { fmtPx } from "./obSignals";

/** GET /market/confirm (engine/analysis/confirm.py): the paper test beside the STRONG alerts. */
export interface ConfirmSignal {
  side: "buy" | "sell";
  state: "watch" | "open" | "closed" | "cancelled";
  time: number;
  price: number;
  stop: number;
  seen: number;
  candles: number;
  entry: number | null;
  /** where the paper trade's stop is now */
  stop_now: number | null;
  /** when it was confirmed or cancelled, and when it ended */
  decided: number | null;
  closed: number | null;
  exit: number | null;
  r: number | null;
  note: string;
}
export interface ConfirmBoard {
  symbol: string;
  settings: { rsi: number; candles: number };
  watch: ConfirmSignal | null;
  signals: ConfirmSignal[];
  record: { watched: number; cancelled: number; closed: number; r: number; strong_closed: number; strong_r: number };
}

/** The line in the top box; null when there is nothing to say. */
export function confirmLine(b: ConfirmBoard | undefined): string | null {
  const w = b?.watch;
  if (!w) return null;
  const word = w.side === "buy" ? "BUY" : "SELL";
  if (w.state === "watch") return `Watching ${fmtPx(w.price)} (${word}, candle ${w.seen} of ${w.candles})`;
  if (w.state === "open") return `${word} confirmed ${fmtPx(w.entry ?? 0)} · stop now ${fmtPx(w.stop_now ?? w.stop)}`;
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

const GREEN = "#16a34a";
const RED = "#dc2626";

/** The confirmed BUY / SELL on the candle that confirmed it, and where it ended. The running
 * one is always drawn, the finished ones with the Strong layer. */
export function confirmMarkers(list: ConfirmSignal[], minutes: number, runningOnly: boolean): SeriesMarker<Time>[] {
  // decided is the second the candle closed: the sign belongs on that candle, not the next
  const at = (t: number) => bucketStart(t - 1, minutes) as UTCTimestamp;
  return list
    .filter((s) => s.state === "open" || (s.state === "closed" && !runningOnly))
    .flatMap((s): SeriesMarker<Time>[] => {
      if (s.entry === null || s.decided === null) return [];
      const buy = s.side === "buy";
      const out: SeriesMarker<Time>[] = [
        {
          time: at(s.decided),
          position: buy ? "belowBar" : "aboveBar",
          shape: buy ? "arrowUp" : "arrowDown",
          color: buy ? GREEN : RED,
          text: `✅ ${buy ? "BUY" : "SELL"} ${fmtPx(s.entry)}`,
        },
      ];
      if (s.closed !== null && s.exit !== null)
        out.push({
          time: at(s.closed),
          position: buy ? "aboveBar" : "belowBar",
          shape: "circle",
          color: (s.r ?? 0) >= 0 ? GREEN : RED,
          text: `✅ EXIT ${fmtPx(s.exit)}${s.r === null ? "" : ` (${s.r >= 0 ? "+" : ""}${s.r.toFixed(1)}R)`}`,
        });
      return out;
    });
}
