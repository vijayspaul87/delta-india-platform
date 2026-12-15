/** Probable trend lines from 30m swing points, worked out live (the same on every chart
 * timeframe): an upper line through the two newest swing highs (LH: lower highs, a falling
 * line; HH: higher highs) and a lower line through the two newest swing lows (HL: higher lows,
 * a rising line; LL: lower lows), each the newest pair that no 30m close has broken since.
 * Blue, dashed, drawn as a ray to the price axis and labelled. Ideas to read the chart with:
 * nothing trades on them. */
import type { Drawing } from "./drawings";
import type { OHLCV } from "./frvp";

export const TL_BUCKET = 1800; // 30m
const LEFT_K = 4; // a swing high / low beats this many 30m candles before it...
const RIGHT_K = 2; // ...and this many after (confirmed 1 hour later)
const LOOKBACK = 240; // points within the last 5 days of 30m candles
const TOLERANCE = 0.0005; // a close this far (0.05 %) past the line doesn't break it yet
export const TL_COLOR = "#2563eb";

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

function swings(bk: Bucket[], high: boolean): number[] {
  const v = (i: number) => (high ? bk[i]!.high : -bk[i]!.low);
  const out: number[] = [];
  for (let i = LEFT_K; i < bk.length - RIGHT_K; i++) {
    let ok = true;
    for (let j = i - LEFT_K; j <= i + RIGHT_K && ok; j++)
      if (j !== i && (v(j) > v(i) || (j < i && v(j) === v(i)))) ok = false;
    if (ok) out.push(i);
  }
  return out;
}

/** The newest unbroken line through two swing highs (above price) or lows (below):
 * [first index, second index] into the buckets, or null. */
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
  if (bk.length < LEFT_K + RIGHT_K + 3) return [];
  const out: Drawing[] = [];
  for (const high of [true, false]) {
    const line = findLine(bk, high);
    if (!line) continue;
    const [i, j] = line;
    const pa = high ? bk[i]!.high : bk[i]!.low;
    const pb = high ? bk[j]!.high : bk[j]!.low;
    const kind = high ? (pb < pa ? "LH" : "HH") : pb > pa ? "HL" : "LL";
    out.push({
      id: high ? "auto-tl-res" : "auto-tl-sup",
      kind: "trend",
      a: { t: high ? bk[i]!.highT : bk[i]!.lowT, p: pa },
      b: { t: high ? bk[j]!.highT : bk[j]!.lowT, p: pb },
      color: TL_COLOR,
      dashed: true,
      ray: true,
      label: `${kind} trend line`,
    });
  }
  return out;
}
