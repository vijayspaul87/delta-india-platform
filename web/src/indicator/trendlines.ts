/** Probable trend lines from 30m swing points, worked out live from the chart's candles:
 * a falling resistance line through two swing highs (the second lower) and a rising support
 * line through two swing lows (the second higher), each the newest one that no 30m close has
 * broken since its first point. Drawn dashed and extended a few hours to the right. Ideas to
 * read the chart with: nothing trades on them. */
import type { Drawing } from "./drawings";
import type { OHLCV } from "./frvp";

export const TL_BUCKET = 1800; // 30m
const SWING_K = 5; // a swing high / low beats this many 30m candles on each side
const LOOKBACK = 240; // first point within the last 5 days of 30m candles
const EXTEND = 6; // 30m candles past the last one
const TOLERANCE = 0.0005; // a close this far (0.05 %) past the line doesn't break it yet

interface Bucket {
  t: number; // start
  high: number;
  highT: number; // time of the chart candle that made the high
  low: number;
  lowT: number;
  close: number;
}

/** The chart's candles grouped into 30m candles (candles of 30m and up stay as they are). */
export function buckets(bars: OHLCV[], span = TL_BUCKET): Bucket[] {
  const out: Bucket[] = [];
  for (const b of bars) {
    const t = Math.floor(b.time / span) * span;
    const last = out[out.length - 1];
    if (last && last.t === t) {
      if (b.high > last.high) {
        last.high = b.high;
        last.highT = b.time;
      }
      if (b.low < last.low) {
        last.low = b.low;
        last.lowT = b.time;
      }
      last.close = b.close;
    } else
      out.push({
        t,
        high: b.high,
        highT: b.time,
        low: b.low,
        lowT: b.time,
        close: b.close,
      });
  }
  return out;
}

function swings(bk: Bucket[], high: boolean, k = SWING_K): number[] {
  const v = (i: number) => (high ? bk[i]!.high : -bk[i]!.low);
  const out: number[] = [];
  for (let i = k; i < bk.length - k; i++) {
    let ok = true;
    for (let j = i - k; j <= i + k && ok; j++)
      if (j !== i && (v(j) > v(i) || (j < i && v(j) === v(i)))) ok = false;
    if (ok) out.push(i);
  }
  return out;
}

/** The newest unbroken line through two swing points: falling highs (resistance) or rising
 * lows (support). [first index, second index] into the buckets, or null. */
export function findLine(bk: Bucket[], high: boolean): [number, number] | null {
  const piv = swings(bk, high);
  const px = (i: number) => (high ? bk[i]!.high : bk[i]!.low);
  const tm = (i: number) => (high ? bk[i]!.highT : bk[i]!.lowT);
  const first = bk.length - LOOKBACK;
  for (let jj = piv.length - 1; jj > 0; jj--) {
    const j = piv[jj]!;
    for (let ii = jj - 1; ii >= 0; ii--) {
      const i = piv[ii]!;
      if (i < first) break;
      if (high ? px(i) <= px(j) : px(i) >= px(j)) continue; // falling highs / rising lows
      const slope = (px(j) - px(i)) / (tm(j) - tm(i));
      let ok = true;
      for (let m = i + 1; m < bk.length && ok; m++) {
        const line = px(i) + slope * (bk[m]!.t + TL_BUCKET - tm(i));
        const c = bk[m]!.close;
        if (high ? c > line * (1 + TOLERANCE) : c < line * (1 - TOLERANCE))
          ok = false;
      }
      if (ok) return [i, j];
    }
  }
  return null;
}

/** The two lines as chart drawings (ids "auto-tl-res" / "auto-tl-sup", not saved). */
export function autoTrendLines(bars: OHLCV[]): Drawing[] {
  const bk = buckets(bars);
  if (bk.length < 2 * SWING_K + 2) return [];
  const end = bk[bk.length - 1]!.t + EXTEND * TL_BUCKET;
  const out: Drawing[] = [];
  for (const high of [true, false]) {
    const line = findLine(bk, high);
    if (!line) continue;
    const [i, j] = line;
    const ta = high ? bk[i]!.highT : bk[i]!.lowT;
    const tb = high ? bk[j]!.highT : bk[j]!.lowT;
    const pa = high ? bk[i]!.high : bk[i]!.low;
    const pb = high ? bk[j]!.high : bk[j]!.low;
    const slope = (pb - pa) / (tb - ta);
    out.push({
      id: high ? "auto-tl-res" : "auto-tl-sup",
      kind: "trend",
      a: { t: ta, p: pa },
      b: { t: end, p: pa + slope * (end - ta) },
      color: high ? "#ef4444" : "#16a34a",
      dashed: true,
    });
  }
  return out;
}
