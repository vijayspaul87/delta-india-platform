// Order-ticket preferences, kept in this browser: lot step per symbol and the reward:risk
// used for the automatic take-profit.
export interface TicketPrefs {
  lot: Record<string, number>; // contracts per lot, per symbol (1 = any size)
  rr: number; // take-profit at rr x the stop distance
  autoTp: boolean;
}

const KEY = "ta.ticket.prefs";
export const DEFAULT_PREFS: TicketPrefs = { lot: {}, rr: 2, autoTp: true };

export function loadPrefs(): TicketPrefs {
  try {
    const v = JSON.parse(
      localStorage.getItem(KEY) ?? "null",
    ) as Partial<TicketPrefs> | null;
    if (v && typeof v === "object")
      return {
        lot: typeof v.lot === "object" && v.lot ? v.lot : {},
        rr: typeof v.rr === "number" && v.rr > 0 ? v.rr : 2,
        autoTp: v.autoTp !== false,
      };
  } catch {
    /* storage blocked or bad JSON */
  }
  return DEFAULT_PREFS;
}

export function savePrefs(p: TicketPrefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* ignore */
  }
}
