import { jsx as _jsx } from "react/jsx-runtime";
// A minimal client-side router for /app/* (no dependency): history API + a path store.
import { useSyncExternalStore } from "react";
export const BASE = "/app";
const listeners = new Set();
function current() {
    const p = window.location.pathname;
    const rest = p.startsWith(BASE) ? p.slice(BASE.length) : p;
    return rest.replace(/\/+$/, "") || "/";
}
export function navigate(to, replace = false) {
    const url = BASE + (to === "/" ? "/" : to);
    if (replace)
        window.history.replaceState(null, "", url);
    else
        window.history.pushState(null, "", url);
    listeners.forEach((l) => l());
}
window.addEventListener("popstate", () => listeners.forEach((l) => l()));
export function usePath() {
    return useSyncExternalStore((cb) => {
        listeners.add(cb);
        return () => listeners.delete(cb);
    }, current);
}
/** Match "/history/:tab" against "/history/fills" -> { tab: "fills" }. */
export function match(pattern, path) {
    const a = pattern.split("/").filter(Boolean);
    const b = path.split("/").filter(Boolean);
    if (a.length !== b.length && !(a.length === b.length + 1 && a[a.length - 1]?.endsWith("?")))
        return null;
    const out = {};
    for (let i = 0; i < a.length; i++) {
        const seg = a[i];
        const val = b[i];
        if (seg.startsWith(":")) {
            if (val !== undefined)
                out[seg.slice(1).replace(/\?$/, "")] = decodeURIComponent(val);
        }
        else if (seg !== val)
            return null;
    }
    return out;
}
export function Link({ to, ...rest }) {
    const onClick = (e) => {
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
            return;
        e.preventDefault();
        navigate(to);
        rest.onClick?.(e);
    };
    return _jsx("a", { href: BASE + to, ...rest, onClick: onClick });
}
