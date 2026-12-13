const KEY = "ta.ticket.prefs";
export const DEFAULT_PREFS = { lot: {}, rr: 2, autoTp: true };
export function loadPrefs() {
    try {
        const v = JSON.parse(localStorage.getItem(KEY) ?? "null");
        if (v && typeof v === "object")
            return {
                lot: typeof v.lot === "object" && v.lot ? v.lot : {},
                rr: typeof v.rr === "number" && v.rr > 0 ? v.rr : 2,
                autoTp: v.autoTp !== false,
            };
    }
    catch {
        /* storage blocked or bad JSON */
    }
    return DEFAULT_PREFS;
}
export function savePrefs(p) {
    try {
        localStorage.setItem(KEY, JSON.stringify(p));
    }
    catch {
        /* ignore */
    }
}
