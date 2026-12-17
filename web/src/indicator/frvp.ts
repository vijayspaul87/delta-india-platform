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

/** A swing point the market turned at. */
export interface Pivot {
  time: number;
  price: number;
  kind: "high" | "low";
}

/** How many earlier swings get their own automatic FRVP besides the last big swing (3 FRVPs
 * in all). */
export const SWING_CHAIN = 2;
/** How many swings back the chain looks before dropping the broken ones. */
const CHAIN_STEPS = 8;
/** How far back (days) each earlier swing is looked for. */
export const CHAIN_DAYS = 5;

/** A real turning point: the highest high (lowest low) within TURN_HOURS either side, so the
 * edge of the look-back in the middle of a move never counts as a swing. */
export const TURN_HOURS = 6;
function turn(bars: OHLCV[], i: number, kind: Pivot["kind"]): boolean {
  const b = bars[i]!;
  const span = TURN_HOURS * 3600;
  for (let j = i - 1; j >= 0 && bars[j]!.time >= b.time - span; j--)
    if (kind === "high" ? bars[j]!.high > b.high : bars[j]!.low < b.low) return false;
  if (i === 0) return false; // no candles before it: can't tell
  for (let j = i + 1; j < bars.length && bars[j]!.time <= b.time + span; j++)
    if (kind === "high" ? bars[j]!.high > b.high : bars[j]!.low < b.low) return false;
  return true;
}

/** The earlier swings for the automatic FRVP chain (30m candles), oldest first. Going back
 * from the start of the last big swing: before a low, the highest swing high of the CHAIN_DAYS
 * before it (where the leg down to that low started); before a high, the lowest swing low. Each one
 * is the nearest swing, so the chain stays close (a far-off older extreme never counts). Every
 * time a swing breaks, the last big swing moves on and the swing it left joins this list.
 * A swing price has gone past since (a lower low after a low, a higher high after a high) is
 * dropped: its profile only repeats the others. */
export function swingChain(bars: OHLCV[], max = SWING_CHAIN): Pivot[] {
  const live = swingLeg(bars);
  if (!live || max <= 0) return [];
  const out: Pivot[] = [];
  const last = bars[bars.length - 1]!.time;
  // the last big swing starts at its low (an up leg) or its high (a down leg)
  let at = live.from;
  let kind: Pivot["kind"] = live.dir === "up" ? "low" : "high";
  for (let step = 0; step < CHAIN_STEPS; step++) {
    const want: Pivot["kind"] = kind === "low" ? "high" : "low";
    let best: OHLCV | null = null;
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i]!;
      if (b.time >= at) break;
      if (b.time < at - CHAIN_DAYS * 86400) continue;
      if (!turn(bars, i, want)) continue;
      if (!best || (want === "high" ? b.high > best.high : b.low < best.low)) best = b;
    }
    if (!best) break;
    out.unshift({
      time: best.time,
      price: want === "high" ? best.high : best.low,
      kind: want,
    });
    [at, kind] = [best.time, want];
  }
  return out.filter((p) => !broken(bars, p, last)).slice(-max);
}

/** Price has gone past a swing since it formed (up to `until`). */
function broken(bars: OHLCV[], p: Pivot, until: number): boolean {
  return bars.some(
    (b) =>
      b.time > p.time &&
      b.time <= until &&
      (p.kind === "high" ? b.high > p.price : b.low < p.price),
  );
}
