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

/** On a light page the pale minor lines turn a deep teal so they read in sunlight. */
export const MINOR_COLOR_LIGHT = "#0e7490";
export function forTone<T extends { color: string }>(lines: T[], light: boolean): T[] {
  return light ? lines.map((l) => (l.color === MINOR_COLOR ? { ...l, color: MINOR_COLOR_LIGHT } : l)) : lines;
}

export const JV_SUP_COLOR = "#16a34a";
export const JV_RES_COLOR = "#dc2626";
export const JV_SHORT_SUP_COLOR = "#4ade80";
export const JV_SHORT_RES_COLOR = "#fb7185";
export const JV_PREFIX = "jv-tl-";
const SHORT_BARS = 80; // short lines: swings among the chart's last 80 candles
const SHORT_LEFT = 3; // a short swing beats 3 candles before ...
const SHORT_RIGHT = 2; // ... and 2 after it
const SHORT_PICK = 6; // look back over this many earlier swings for the line's start

/** Small swing highs (lows) of the chart's own candles, as indexes. */
function smallSwings(bars: OHLCV[], high: boolean, from: number): number[] {
  const v = (i: number) => (high ? bars[i]!.high : -bars[i]!.low);
  const out: number[] = [];
  for (let i = Math.max(from, SHORT_LEFT); i < bars.length - SHORT_RIGHT; i++) {
    let ok = true;
    for (let j = i - SHORT_LEFT; j <= i + SHORT_RIGHT && ok; j++)
      if (j !== i && (v(j) > v(i) || (j < i && v(j) === v(i)))) ok = false;
    if (ok) out.push(i);
  }
  return out;
}

export interface ShortLine {
  i: number; // start swing
  j: number; // touch swing
  broken: boolean; // a close since the touch went through it: the swing trend may be turning
}

/** The short line through the latest higher lows (lows) or lower highs (highs): the newest
 * swing and the nearest earlier one past it (lower low / higher high), with no close through
 * the line between them. Broken when a close after the touch went through it. */
export function shortLine(bars: OHLCV[], high: boolean): ShortLine | null {
  const from = Math.max(0, bars.length - SHORT_BARS);
  const piv = smallSwings(bars, high, from);
  const px = (k: number) => (high ? bars[k]!.high : bars[k]!.low);
  const through = (i: number, j: number, m: number) => {
    const line = px(i) + ((px(j) - px(i)) / (j - i)) * (m - i);
    return high ? bars[m]!.close > line * (1 + CROSS_TOL) : bars[m]!.close < line * (1 - CROSS_TOL);
  };
  for (let b = piv.length - 1; b >= Math.max(1, piv.length - 2); b--) {
    const j = piv[b]!;
    for (let a = b - 1; a >= Math.max(0, b - SHORT_PICK); a--) {
      const i = piv[a]!;
      if (j - i < 3) continue;
      if (high ? px(j) >= px(i) : px(j) <= px(i)) continue; // a lower high / higher low only
      let clean = true;
      for (let m = i + 1; m < j && clean; m++) if (through(i, j, m)) clean = false;
      if (!clean) continue;
      let broken = false;
      for (let m = j + 1; m < bars.length && !broken; m++) if (through(i, j, m)) broken = true;
      return { i, j, broken };
    }
  }
  return null;
}

/** Trend lines Jarvis draws when asked ("plot trendlines"), saved as your own drawings
 * (a ray to the price axis, labelled "Jarvis …"): move them, keep them or delete them. Ids
 * start "jv-tl-" so asking again replaces the earlier set.
 * - outer: the same swing rule as the automatic lines on the chart's own candles (the last
 *   200), solid red / green;
 * - short: through the latest lower highs and higher lows (small swings of the last 80
 *   candles), dashed, lighter; "broken" when price has closed through one since: the first
 *   sign of a reversal. */
export function jarvisTrendLines(bars: OHLCV[], minutes: number, stamp: string): Drawing[] {
  const outer = autoTrendLines(bars, minutes).map((d) => {
    const res = d.id.endsWith("res");
    return {
      ...d,
      id: `${JV_PREFIX}${stamp}-${res ? "res" : "sup"}`,
      color: res ? JV_RES_COLOR : JV_SUP_COLOR,
      dashed: false,
      label: `Jarvis ${d.label ?? ""}`.trim(),
    };
  });
  const out: Drawing[] = [...outer];
  const tf = tfName(minutes);
  for (const high of [true, false]) {
    const l = shortLine(bars, high);
    if (!l) continue;
    const a = { t: bars[l.i]!.time, p: high ? bars[l.i]!.high : bars[l.i]!.low };
    const b = { t: bars[l.j]!.time, p: high ? bars[l.j]!.high : bars[l.j]!.low };
    // the same line as an outer one: once is enough
    if (outer.some((d) => d.a.t === a.t && d.b?.t === b.t)) continue;
    const name = high ? "LH" : "HL";
    out.push({
      id: `${JV_PREFIX}${stamp}-short-${high ? "res" : "sup"}`,
      kind: "trend",
      a,
      b,
      color: high ? JV_SHORT_RES_COLOR : JV_SHORT_SUP_COLOR,
      dashed: true,
      ray: true,
      label: `Jarvis short ${name} ${tf}${l.broken ? (high ? " · broken ↑" : " · broken ↓") : ""}`,
    });
  }
  return out;
}

/** One line for the owner about what was drawn: which short lines price has broken. */
export function jarvisLinesNote(lines: Drawing[], res: string): string {
  const base = `Jarvis drew ${lines.length} trend line${lines.length > 1 ? "s" : ""} on ${res}`;
  const up = lines.some((d) => d.label?.includes("broken ↑"));
  const down = lines.some((d) => d.label?.includes("broken ↓"));
  const turn = up && down
    ? ": both short lines broken (choppy, no clear side)"
    : up
      ? ": the short lower-high line is broken upward (a possible turn up)"
      : down
        ? ": the short higher-low line is broken downward (a possible turn down)"
        : "";
  return `${base}${turn}. Click one to move or delete it.`;
}
