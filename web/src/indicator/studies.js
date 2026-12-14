/** Classic chart studies: EMAs and RSI, computed like TradingView's ta.ema / ta.rsi. */
import { change, ema, rma } from "./series";
export const EMAS = [
    { len: 13, color: "#f5c542" }, // yellow
    { len: 20, color: "#2ec4b6" }, // teal
    { len: 50, color: "#ff8c42" }, // orange
    { len: 150, color: "#c77dff" }, // purple
];
export const RSI_LEN = 14;
/** ta.rsi: 100 - 100 / (1 + rma(gain) / rma(loss)); 100 when there are no losses. */
export function rsi(close, len = RSI_LEN) {
    const ch = change(close);
    const up = rma(ch.map((v) => (Number.isNaN(v) ? NaN : Math.max(v, 0))), len);
    const down = rma(ch.map((v) => (Number.isNaN(v) ? NaN : Math.max(-v, 0))), len);
    return up.map((u, i) => {
        const d = down[i];
        if (Number.isNaN(u) || Number.isNaN(d))
            return NaN;
        if (d === 0)
            return 100;
        if (u === 0)
            return 0;
        return 100 - 100 / (1 + u / d);
    });
}
export { ema };
export const DEFAULT_STUDIES = { ema: { 13: true, 20: true, 50: true, 150: true }, rsi: true };
const KEY = "chart.studies"; // display preference only (no data, no tokens)
export function loadStudies() {
    try {
        const raw = JSON.parse(localStorage.getItem(KEY) ?? "null");
        if (!raw)
            return DEFAULT_STUDIES;
        return { ema: { ...DEFAULT_STUDIES.ema, ...(raw.ema ?? {}) }, rsi: raw.rsi ?? true };
    }
    catch {
        return DEFAULT_STUDIES;
    }
}
export function saveStudies(p) {
    try {
        localStorage.setItem(KEY, JSON.stringify(p));
    }
    catch {
        /* private mode: preferences just are not kept */
    }
}
