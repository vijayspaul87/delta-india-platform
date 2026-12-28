/** Classic chart studies: EMAs and RSI, computed like TradingView's ta.ema / ta.rsi. */
import { change, ema, rma, sma, type Series } from "./series";

export const EMAS = [
  { len: 13, color: "#f5c542" }, // yellow
  { len: 20, color: "#2ec4b6" }, // teal
  { len: 50, color: "#ff8c42" }, // orange
  { len: 150, color: "#c77dff" }, // purple
] as const;

export const RSI_LEN = 14;

/** ta.rsi: 100 - 100 / (1 + rma(gain) / rma(loss)); 100 when there are no losses. */
export function rsi(close: Series, len = RSI_LEN): Series {
  const ch = change(close);
  const up = rma(
    ch.map((v) => (Number.isNaN(v) ? NaN : Math.max(v, 0))),
    len,
  );
  const down = rma(
    ch.map((v) => (Number.isNaN(v) ? NaN : Math.max(-v, 0))),
    len,
  );
  return up.map((u, i) => {
    const d = down[i]!;
    if (Number.isNaN(u) || Number.isNaN(d)) return NaN;
    if (d === 0) return 100;
    if (u === 0) return 0;
    return 100 - 100 / (1 + u / d);
  });
}

export const MACD = { fast: 12, slow: 26, signal: 9 } as const;
export const MACD_COLORS = {
  up: "#8cff66", // MACD over its signal line
  down: "#ef6461", // under it
  signal: "#f7f06d",
  histUp: "#7ffcff", // over zero and growing
  histUpWeak: "#5b5bf6", // over zero, shrinking
  histDown: "#ef6461", // under zero and falling
  histDownWeak: "#a05a5a", // under zero, recovering
} as const;

export interface MacdPoint {
  macd: number;
  signal: number;
  hist: number;
  line: string;
  bar: string;
  /** the MACD crossed its signal line on this candle */
  cross: "up" | "down" | null;
}

/** CM_Ult_MacD_MTF's defaults on the chart's own timeframe: EMA 12 - EMA 26, a 9-bar SIMPLE average as
 * the signal (TradingView's own MACD uses an EMA there), the four histogram colours, and the crosses.
 * One entry per candle, null until all lines exist. */
export function macd(close: Series): (MacdPoint | null)[] {
  const slow = ema(close, MACD.slow);
  const m = ema(close, MACD.fast).map((v, i) => v - slow[i]!);
  const sig = sma(m, MACD.signal);
  return m.map((v, i) => {
    const s = sig[i]!;
    if (Number.isNaN(s)) return null;
    const hist = v - s;
    const was = i ? m[i - 1]! - sig[i - 1]! : NaN; // comparisons with na are false, as in Pine
    const C = MACD_COLORS;
    return {
      macd: v,
      signal: s,
      hist,
      line: hist >= 0 ? C.up : C.down,
      bar: hist > 0 ? (hist < was ? C.histUpWeak : C.histUp) : hist > was ? C.histDownWeak : C.histDown,
      cross: hist >= 0 && was < 0 ? "up" : hist < 0 && was >= 0 ? "down" : null,
    };
  });
}

export { ema };

export interface StudyPrefs {
  ema: Record<number, boolean>;
  rsi: boolean;
}

export const DEFAULT_STUDIES: StudyPrefs = { ema: { 13: true, 20: true, 50: true, 150: true }, rsi: true };

const KEY = "chart.studies"; // display preference only (no data, no tokens)

export function loadStudies(): StudyPrefs {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<StudyPrefs> | null;
    if (!raw) return DEFAULT_STUDIES;
    return { ema: { ...DEFAULT_STUDIES.ema, ...(raw.ema ?? {}) }, rsi: raw.rsi ?? true };
  } catch {
    return DEFAULT_STUDIES;
  }
}

export function saveStudies(p: StudyPrefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* private mode: preferences just are not kept */
  }
}
