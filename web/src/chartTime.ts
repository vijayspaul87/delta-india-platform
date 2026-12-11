/** Chart timeframes, mirroring api/routes/market.py: bars not stored by the market data agent
 * are built from a stored resolution, aligned to midnight UTC (as TradingView does on 24/7
 * markets, so a 7m bar starts at 00:00 every day). */

export const RES_MIN: Record<string, number> = {
  "1m": 1, "3m": 3, "5m": 5, "7m": 7, "10m": 10, "15m": 15, "30m": 30,
  "1h": 60, "2h": 120, "4h": 240, "1d": 1440,
}; // prettier-ignore

/** The stored resolution a timeframe is read or built from; undefined if none fits. */
export function baseResolution(res: string, stored: string[]): string | undefined {
  if (stored.includes(res)) return res;
  const want = RES_MIN[res];
  if (!want) return undefined;
  let best: [number, string] | undefined;
  for (const r of stored) {
    const m = RES_MIN[r];
    if (m && m < want && want % m === 0 && (!best || m > best[0])) best = [m, r];
  }
  return best?.[1];
}

/** Start (epoch seconds) of the bar containing `sec`, counted from midnight UTC. */
export function bucketStart(sec: number, minutes: number): number {
  const day = Math.floor(sec / 86400) * 86400;
  return day + Math.floor((sec - day) / 60 / minutes) * minutes * 60;
}

type Num = string | number | null;

export interface LiveCandle {
  time: number;
  open: Num;
  high: Num;
  low: Num;
  close: Num;
  volume: Num;
}

/** Fold a live candle of the stored base resolution into a built timeframe's bars at once:
 * same bar -> widen high/low and move the close; a newer bar -> start it. Volume is left to
 * the periodic re-read (the base candle's own volume would be double counted). */
export function mergeBase<T extends LiveCandle>(bars: T[], ev: LiveCandle, minutes: number): T[] {
  const start = bucketStart(ev.time, minutes);
  const last = bars.at(-1);
  if (!last || start > last.time)
    return [...bars, { ...ev, time: start, volume: ev.volume } as T];
  if (start < last.time) return bars;
  const merged = {
    ...last,
    high: String(Math.max(Number(last.high), Number(ev.high))),
    low: String(Math.min(Number(last.low), Number(ev.low))),
    close: ev.close,
  };
  return [...bars.slice(0, -1), merged];
}
