/** Fixed Range Volume Profile (FRVP) for a chart drawing: the volume traded at each price
 * between two times, split into rising-candle (up) and falling-candle (down) volume, with
 * the POC (busiest price), the value area (70 % of the volume, VAL..VAH) and the major
 * low-volume gaps: price zones the market crossed fast with little trading, which price
 * often comes back to fill. Each candle's volume is spread evenly over the prices it touched.
 * Candles without volume (mark price) count as one unit each (a time profile, TPO). */

export interface OHLCV {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ProfileRow {
  lo: number;
  hi: number;
  up: number;
  down: number;
}

export interface Profile {
  rows: ProfileRow[];
  max: number; // the largest row total
  poc: number;
  vah: number;
  val: number;
  gaps: { lo: number; hi: number }[];
  top: number;
  bottom: number;
  byVolume: boolean; // false: no volume in these candles, a time profile instead
}

export const VA_SHARE = 0.7;
export const GAP_SHARE = 0.35; // a row with under 35 % of the average row volume is "thin"
export const GAP_MIN_ROWS = 3; // ... and a gap is at least 3 thin rows in a row (one thicker
// row inside doesn't split it)
export const GAP_EDGE = 0.6; // a gap widens over its rows under 60 % of the average

export function computeProfile(
  bars: OHLCV[],
  t1: number,
  t2: number,
  nRows = 70,
): Profile | null {
  const from = Math.min(t1, t2);
  const to = Math.max(t1, t2);
  const sel = bars.filter((b) => b.time >= from && b.time <= to);
  if (sel.length < 3) return null;
  const top = Math.max(...sel.map((b) => b.high));
  const bottom = Math.min(...sel.map((b) => b.low));
  if (!(top > bottom)) return null;
  const byVolume = sel.some((b) => b.volume > 0);
  const step = (top - bottom) / nRows;
  const rows: ProfileRow[] = Array.from({ length: nRows }, (_, i) => ({
    lo: bottom + i * step,
    hi: bottom + (i + 1) * step,
    up: 0,
    down: 0,
  }));
  for (const b of sel) {
    const v = byVolume ? b.volume : 1;
    if (!(v > 0)) continue;
    const i0 = Math.max(
      0,
      Math.min(nRows - 1, Math.floor((b.low - bottom) / step)),
    );
    // a high exactly on a row edge belongs to the row below (rows are [lo, hi))
    const i1 = Math.max(
      i0,
      Math.min(nRows - 1, Math.ceil((b.high - bottom) / step) - 1),
    );
    const each = v / (i1 - i0 + 1);
    const rising = b.close >= b.open;
    for (let i = i0; i <= i1; i++) {
      if (rising) rows[i]!.up += each;
      else rows[i]!.down += each;
    }
  }
  const tot = rows.map((r) => r.up + r.down);
  const all = tot.reduce((a, b) => a + b, 0);
  let pi = 0;
  tot.forEach((v, i) => {
    if (v > tot[pi]!) pi = i;
  });
  // value area: grow from the POC toward the bigger neighbour until 70 % of the volume
  let lo = pi;
  let hi = pi;
  let acc = tot[pi]!;
  while (acc < VA_SHARE * all && (lo > 0 || hi < nRows - 1)) {
    const up = hi < nRows - 1 ? tot[hi + 1]! : -1;
    const dn = lo > 0 ? tot[lo - 1]! : -1;
    if (up >= dn) acc += tot[++hi]!;
    else acc += tot[--lo]!;
  }
  // gaps: runs of thin rows (one thicker row inside is bridged), at least GAP_MIN_ROWS,
  // widened up and down over the rows still under GAP_EDGE: the whole thin area, edges of
  // the range included (the thin tail where a move turned)
  const mean = all / nRows; // not the median: a big gap makes most rows thin
  const thin = tot.map((v) => v < GAP_SHARE * mean);
  const light = tot.map((v) => v < GAP_EDGE * mean);
  const gaps: { lo: number; hi: number }[] = [];
  let i = 0;
  while (i < nRows) {
    if (!thin[i]) {
      i++;
      continue;
    }
    let j = i;
    let n = 1;
    while (j + 1 < nRows && (thin[j + 1] || (j + 2 < nRows && thin[j + 2]))) {
      j++;
      if (thin[j]) n++;
    }
    if (n >= GAP_MIN_ROWS) {
      let a = i;
      let b = j;
      while (a > 0 && light[a - 1]) a--;
      while (b < nRows - 1 && light[b + 1]) b++;
      const last = gaps[gaps.length - 1];
      if (last && rows[a]!.lo <= last.hi)
        last.hi = rows[b]!.hi; // touching: one box
      else gaps.push({ lo: rows[a]!.lo, hi: rows[b]!.hi });
    }
    i = j + 1;
  }
  gaps.sort((a, b) => b.hi - b.lo - (a.hi - a.lo));
  return {
    rows,
    max: tot[pi]!,
    poc: (rows[pi]!.lo + rows[pi]!.hi) / 2,
    vah: rows[hi]!.hi,
    val: rows[lo]!.lo,
    gaps: gaps.slice(0, 4), // the major ones
    top,
    bottom,
    byVolume,
  };
}

/** The last big swing, for the automatic FRVP: between the highest high and the lowest low
 * of the last 3 days (30m candles), in the order they came (a high then a low: a down leg).
 * Once price has come back 61.8 % or more of that leg from its end, the move since the end is
 * the new leg (a reversal); less is a pullback and the profile stays on the big leg. A new
 * extreme extends the leg live. From the candle with the leg's start extreme to the one with
 * its end extreme. */
export const SWING_DAYS = 3;
export function swingLeg(bars: OHLCV[]): {
  from: number;
  to: number;
  high: number;
  low: number;
  dir: "up" | "down";
} | null {
  if (!bars.length) return null;
  const since = bars[bars.length - 1]!.time - SWING_DAYS * 86400;
  const recent = bars.filter((b) => b.time > since);
  if (recent.length < 10) return null;
  const extreme = (xs: OHLCV[], high: boolean) =>
    xs.reduce(
      (m, b) => ((high ? b.high > m.high : b.low < m.low) ? b : m),
      xs[0]!,
    );
  const hi = extreme(recent, true);
  const lo = extreme(recent, false);
  const down = hi.time < lo.time;
  let [start, end] = down ? [hi, lo] : [lo, hi];
  const size = hi.high - lo.low;
  // since the end: back 61.8 % or more -> a reversal, the new leg runs from the end
  const after = recent.filter((b) => b.time > end.time);
  if (after.length) {
    const back = extreme(after, down); // the bounce high after a down leg (low after an up)
    const moved = down ? back.high - end.low : end.high - back.low;
    if (moved >= 0.618 * size) [start, end] = [end, back];
  }
  const up =
    start.time === lo.time ? true : start.time === hi.time ? false : !down;
  const high = up ? end.high : start.high;
  const low = up ? start.low : end.low;
  return { from: start.time, to: end.time, high, low, dir: up ? "up" : "down" };
}

/** A swing point the market turned at (confirmed by the 61.8 % rule below). */
export interface Pivot {
  time: number;
  price: number;
  kind: "high" | "low";
}

/** Swing points over all the candles (a zigzag): a leg turns once price comes back 61.8 % of
 * it from its extreme, and at least `minMove` (so small wiggles never count). The point it
 * turned at is a pivot; the newest leg is still running (its extreme is not a pivot yet). */
export function swingPivots(bars: OHLCV[], minMove: number): Pivot[] {
  const out: Pivot[] = [];
  if (bars.length < 2 || !(minMove > 0)) return out;
  // until the first move of minMove the direction is unknown
  let hi = bars[0]!;
  let lo = bars[0]!;
  let i = 1;
  let dir: "up" | "down" | null = null;
  let start = 0; // the leg's start price
  let ext = bars[0]!; // the leg's extreme so far
  for (; i < bars.length && !dir; i++) {
    const b = bars[i]!;
    if (b.high > hi.high) hi = b;
    if (b.low < lo.low) lo = b;
    if (hi.high - lo.low >= minMove) {
      dir = hi.time < lo.time ? "down" : "up";
      start = dir === "down" ? hi.high : lo.low;
      ext = dir === "down" ? lo : hi;
      out.push(
        dir === "down"
          ? { time: hi.time, price: hi.high, kind: "high" }
          : { time: lo.time, price: lo.low, kind: "low" },
      );
    }
  }
  for (; i < bars.length; i++) {
    const b = bars[i]!;
    if (dir === "down") {
      if (b.low < ext.low) {
        ext = b;
        continue;
      }
      const leg = start - ext.low;
      if (b.high - ext.low >= Math.max(0.618 * leg, minMove)) {
        out.push({ time: ext.time, price: ext.low, kind: "low" });
        [dir, start, ext] = ["up", ext.low, b];
      }
    } else {
      if (b.high > ext.high) {
        ext = b;
        continue;
      }
      const leg = ext.high - start;
      if (ext.high - b.low >= Math.max(0.618 * leg, minMove)) {
        out.push({ time: ext.time, price: ext.high, kind: "high" });
        [dir, start, ext] = ["down", ext.high, b];
      }
    }
  }
  return out;
}

/** How many earlier swings get their own automatic FRVP besides the last big swing. */
export const SWING_CHAIN = 3;

/** The earlier big swings for the automatic FRVP chain, oldest first: each swing the market
 * turned at before the last big swing started. Every time a swing breaks the last big swing
 * moves on and the swing it left behind joins this list, so an FRVP from each of them runs
 * on to the latest candle. A small move is half the last 3 days' range or less. */
export function swingChain(bars: OHLCV[], max = SWING_CHAIN): Pivot[] {
  const live = swingLeg(bars);
  if (!live || max <= 0) return [];
  const pivots = swingPivots(bars, 0.5 * rangeOf(bars));
  return pivots.filter((p) => p.time < live.from).slice(-max);
}

/** The high - low of the last SWING_DAYS days. */
function rangeOf(bars: OHLCV[]): number {
  const since = bars[bars.length - 1]!.time - SWING_DAYS * 86400;
  let hi = -Infinity;
  let lo = Infinity;
  for (const b of bars) {
    if (b.time <= since) continue;
    if (b.high > hi) hi = b.high;
    if (b.low < lo) lo = b.low;
  }
  return hi > lo ? hi - lo : 0;
}
