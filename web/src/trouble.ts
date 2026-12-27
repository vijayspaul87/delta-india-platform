// Is the live feed or a money agent down? One answer for every screen (components/LiveStatus.tsx).
import type { LiveState } from "./stream";

export interface Trouble {
  /** bad: what you see or send can't be trusted now; warn: worth knowing */
  tone: "bad" | "warn";
  text: string;
}

const OFFLINE_MS = 5_000; // a page load or a quick reconnect is not news
const PRICE_MS = 60_000;
const mins = (ms: number) => (ms < 120_000 ? `${Math.round(ms / 1000)} s` : `${Math.round(ms / 60_000)} min`);

/** The worst thing wrong with the live feed or the money agents, in words; null when all is well. */
export function trouble(s: Pick<LiveState, "connected" | "since" | "priceAt" | "health">, now: number): Trouble | null {
  if (!s.connected) {
    const off = now - s.since;
    return off < OFFLINE_MS
      ? null
      : { tone: "bad", text: `Not connected for ${mins(off)}. Prices and positions may be old. Reconnecting…` };
  }
  const quiet = now - Math.max(s.since, s.priceAt ?? 0);
  if (quiet > PRICE_MS) return { tone: "bad", text: `No new price for ${mins(quiet)}. Prices on this screen are old.` };
  const h = s.health;
  if (!Object.keys(h).length) return null; // the first health report is still on its way
  const down = (a: string) => a in h && !h[a];
  if (down("execution") && down("risk"))
    return { tone: "warn", text: "Trading is off: new orders and closes will not go out from here." };
  if (down("execution")) return { tone: "bad", text: "Execution is not running: orders and closes will not go out." };
  if (down("risk")) return { tone: "bad", text: "Risk is not running: orders are not being checked or sent." };
  if (down("reconciliation"))
    return { tone: "bad", text: "The account check is not running: positions and orders may be old." };
  return null;
}
