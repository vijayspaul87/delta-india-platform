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
