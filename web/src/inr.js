/** Rupee display: amounts stay in USD; the owner's USD -> INR rate (Settings -> Account,
 * stored on the server, sent with /app-config) adds "≈ ₹..." next to them. No rate: nothing. */
import { useSyncExternalStore } from "react";
let rate = null;
const listeners = new Set();
export function setUsdInr(v) {
    const n = v === null || v === undefined || v === "" ? null : Number(v);
    rate = n && Number.isFinite(n) && n > 0 ? n : null;
    listeners.forEach((l) => l());
}
export function useUsdInr() {
    return useSyncExternalStore((l) => {
        listeners.add(l);
        return () => listeners.delete(l);
    }, () => rate);
}
/** "≈ ₹5,845" ("≈ +₹5,845" when signed), Indian digit grouping; "" without a rate. */
export function inrText(usd, r, signed = false) {
    if (r === null || usd === null || usd === undefined || usd === "")
        return "";
    const n = Number(usd);
    if (!Number.isFinite(n))
        return "";
    const v = Math.round(n * r);
    const sign = v < 0 ? "-" : signed && v > 0 ? "+" : "";
    return `≈ ${sign}₹${Math.abs(v).toLocaleString("en-IN")}`;
}
