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
export const GAP_SHARE = 0.2; // a row with under 20 % of the average row volume is "thin"
export const GAP_MIN_ROWS = 3; // ... and a gap is at least 3 thin rows in a row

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
  // gaps: runs of thin rows with heavier rows on both sides (inside the range, not its edges)
  const mean = all / nRows; // not the median: a big gap makes most rows thin
  const thin = tot.map((v) => v < GAP_SHARE * mean);
  const gaps: { lo: number; hi: number }[] = [];
  let i = 0;
  while (i < nRows) {
    if (!thin[i]) {
      i++;
      continue;
    }
    let j = i;
    while (j + 1 < nRows && thin[j + 1]) j++;
    if (i > 0 && j < nRows - 1 && j - i + 1 >= GAP_MIN_ROWS)
      gaps.push({ lo: rows[i]!.lo, hi: rows[j]!.hi });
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

/** The live FRVP range: from the candle with the previous UTC day's high to the candle with
 * today's lowest low so far ("today" = the UTC day of the newest candle). Moves with every
 * new low, and to the next day by itself. */
export function liveSwing(
  bars: OHLCV[],
): { from: number; to: number; high: number; low: number } | null {
  if (!bars.length) return null;
  const today = Math.floor(bars[bars.length - 1]!.time / 86400) * 86400;
  let hi: OHLCV | null = null;
  let lo: OHLCV | null = null;
  for (const b of bars) {
    if (b.time >= today - 86400 && b.time < today && (!hi || b.high > hi.high))
      hi = b;
    if (b.time >= today && (!lo || b.low < lo.low)) lo = b;
  }
  if (!hi || !lo) return null;
  return { from: hi.time, to: lo.time, high: hi.high, low: lo.low };
}

/** The bounce after today's low: from the candle with today's lowest low to the newest
 * candle, once price is at least `minPct` % above that low (a significant move back up) and
 * a few candles have passed. Null otherwise. Shown as a second live FRVP. */
export function bounceSwing(
  bars: OHLCV[],
  minPct = 0.75,
): { from: number; to: number; high: number; low: number } | null {
  const s = liveSwing(bars);
  if (!s) return null;
  let high = -Infinity;
  let n = 0;
  for (const b of bars)
    if (b.time >= s.to) {
      high = Math.max(high, b.high);
      n++;
    }
  const last = bars[bars.length - 1]!;
  if (n < 4 || ((high - s.low) / s.low) * 100 < minPct) return null;
  return { from: s.to, to: last.time, high, low: s.low };
}
