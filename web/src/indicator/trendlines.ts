/** Probable trend lines from 30m candles, worked out live (the same on every chart timeframe),
 * the way one draws them by hand:
 * - upper: from the highest high of the last 5 days through the newest lower high that no 30m
 *   close has crossed since ("LH"); if none, the line touching the later highs from above;
 * - lower: from the lowest low through the newest higher low no close has crossed ("HL"); if
 *   none, the line touching the later lows from below.
 * The touch is at least 3 hours after the start (nearby candles make steep, meaningless
 * lines). A breakout re-anchors the line on the breaking candle. Blue, dashed, a ray to the
 * price axis, labelled. Ideas to read the chart with: nothing trades on them. */
import type { Drawing } from "./drawings";
import type { OHLCV } from "./frvp";

export const TL_BUCKET = 1800; // 30m
const LOOKBACK = 240; // the last 5 days of 30m candles
const MIN_GAP = 6; // the touch at least 6 candles (3 h) after the start
const CROSS_TOL = 0.0015; // a close up to 0.15 % past the line doesn't cross it (as by eye)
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

/** Swing highs (lows): beat 4 candles before and 2 after (confirmed an hour later). */
function swings(bk: Bucket[], high: boolean): number[] {
  const v = (i: number) => (high ? bk[i]!.high : -bk[i]!.low);
  const out: number[] = [];
  for (let i = 4; i < bk.length - 2; i++) {
    let ok = true;
    for (let j = i - 4; j <= i + 2 && ok; j++)
      if (j !== i && (v(j) > v(i) || (j < i && v(j) === v(i)))) ok = false;
    if (ok) out.push(i);
  }
  return out;
}

/** [start, touch] bucket indexes of the upper (high) or lower line, or null: from the
 * extreme of the last 5 days through the newest swing high (low) at least 3 h later that no
 * 30m close has crossed since the start (the line one draws through the latest lower high);
 * if none, the line touching the later highs (lows) from outside. */
export function findLine(
  bk: Bucket[],
  high: boolean,
  lookback = LOOKBACK,
): [number, number] | null {
  const first = Math.max(0, bk.length - lookback);
  const px = (i: number) => (high ? bk[i]!.high : bk[i]!.low);
  let a = first;
  for (let i = first; i < bk.length; i++)
    if (high ? px(i) >= px(a) : px(i) <= px(a)) a = i; // the newest extreme
  const crossed = (j: number) => {
    const slope = (px(j) - px(a)) / (j - a);
    for (let m = a + 1; m < bk.length; m++) {
      const line = px(a) + slope * (m - a);
      if (
        high
          ? bk[m]!.close > line * (1 + CROSS_TOL)
          : bk[m]!.close < line * (1 - CROSS_TOL)
      )
        return true;
    }
    return false;
  };
  const piv = swings(bk, high).filter((j) => j >= a + MIN_GAP);
  for (let k = piv.length - 1; k >= 0; k--)
    if (!crossed(piv[k]!)) return [a, piv[k]!];
  let best: number | null = null;
  let bestSlope = 0;
  for (let j = a + MIN_GAP; j < bk.length; j++) {
    const slope = (px(j) - px(a)) / (j - a);
    // upper: the least falling line from the top keeps every high under it
    if (best === null || (high ? slope > bestSlope : slope < bestSlope)) {
      best = j;
      bestSlope = slope;
    }
  }
  return best === null ? null : [a, best];
}

export const MINOR_COLOR = "#22d3ee";
const tfName = (m: number) =>
  m >= 1440 ? `${m / 1440}d` : m >= 60 ? `${m / 60}h` : `${m}m`;
export const MINOR_BARS = 200; // minor lines: the chart's last 200 candles

/** The two lines as chart drawings, not saved. Default: 30m candles over 5 days, ids
 * "auto-tl-res" / "auto-tl-sup". With `minutes` (the chart's timeframe): its own candles over
 * the last 200, labelled with the timeframe; below 30m "minor" (lighter, ids
 * "auto-tl-minor-*", drawn with the 30m lines), above 30m blue (in place of the 30m lines).
 * They follow the timeframe as it changes. */
export function autoTrendLines(bars: OHLCV[], minutes?: number): Drawing[] {
  const own = minutes !== undefined;
  const minor = own && minutes < 30;
  const bk = buckets(bars, own ? minutes * 60 : TL_BUCKET);
  const out: Drawing[] = [];
  for (const high of [true, false]) {
    const line = findLine(bk, high, own ? MINOR_BARS : LOOKBACK);
    if (!line) continue;
    const [i, j] = line;
    const pa = high ? bk[i]!.high : bk[i]!.low;
    const pb = high ? bk[j]!.high : bk[j]!.low;
    const kind = high ? (pb < pa ? "LH" : "HH") : pb > pa ? "HL" : "LL";
    out.push({
      id: `auto-tl-${minor ? "minor-" : ""}${high ? "res" : "sup"}`,
      kind: "trend",
      a: { t: high ? bk[i]!.highT : bk[i]!.lowT, p: pa },
      b: { t: high ? bk[j]!.highT : bk[j]!.lowT, p: pb },
      color: minor ? MINOR_COLOR : TL_COLOR,
      dashed: true,
      ray: true,
      label: own ? `${kind} ${tfName(minutes)}` : `${kind} trend line`,
    });
  }
  return out;
}

export const JV_SUP_COLOR = "#16a34a";
export const JV_RES_COLOR = "#dc2626";
export const JV_PREFIX = "jv-tl-";

/** Trend lines Jarvis draws when asked ("plot trendlines"): the same swing-high / swing-low
 * rule as the automatic lines, on the chart's own candles (the last 200), but saved as your
 * own drawings (solid, a ray to the price axis, labelled "Jarvis …"): move them, keep them or
 * delete them. Ids start "jv-tl-" so asking again replaces the earlier pair. */
export function jarvisTrendLines(bars: OHLCV[], minutes: number, stamp: string): Drawing[] {
  return autoTrendLines(bars, minutes).map((d) => {
    const res = d.id.endsWith("res");
    return {
      ...d,
      id: `${JV_PREFIX}${stamp}-${res ? "res" : "sup"}`,
      color: res ? JV_RES_COLOR : JV_SUP_COLOR,
      dashed: false,
      label: `Jarvis ${d.label ?? ""}`.trim(),
    };
  });
}
