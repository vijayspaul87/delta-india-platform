// Light / dark theme: a data-theme attribute on <html> switches the CSS variables; charts read
// their colours from chartColors(). Black is the default; the choice is kept in this browser.
import { useSyncExternalStore } from "react";
export const THEMES = [
    ["black", "Black"],
    ["dark", "Dark"],
    ["aurora", "Aurora"],
    ["ocean", "Ocean"],
    ["sunset", "Sunset"],
    ["light", "Light"],
];
const DEFAULT = "black";
const BAR = {
    black: "#000000",
    dark: "#151c26",
    aurora: "#0d1023",
    ocean: "#04141d",
    sunset: "#1a0e1d",
    light: "#f3f5f9",
};
const KEY = "ta.theme";
const listeners = new Set();
export const CHART_COLORS = {
    dark: {
        bg: "#18202b",
        text: "#c9d1d9",
        grid: "#243041",
        border: "#2e3b4d",
        mid: "#5c6776",
        up: "#2ec4a0",
        down: "#ff5f6d",
    },
    light: {
        bg: "#ffffff",
        text: "#3a4656",
        grid: "#eef1f6",
        border: "#dbe1ea",
        mid: "#a3adba",
        up: "#0f9d7a",
        down: "#e5484d",
    },
    aurora: {
        bg: "#11142b",
        text: "#c9cdf5",
        grid: "#1c2145",
        border: "#2a3160",
        mid: "#5d6496",
        up: "#22d3a6",
        down: "#ff5c8a",
    },
    black: {
        bg: "#050505",
        text: "#c8ccd2",
        grid: "#151515",
        border: "#262626",
        mid: "#4a4a4a",
        up: "#00e396",
        down: "#ff3d71",
    },
    ocean: {
        bg: "#06202b",
        text: "#bfe3ea",
        grid: "#0c2e3b",
        border: "#164252",
        mid: "#3d6b78",
        up: "#34d399",
        down: "#fb7185",
    },
    sunset: {
        bg: "#1c1020",
        text: "#f1d9d2",
        grid: "#2a1830",
        border: "#3d2442",
        mid: "#7a5470",
        up: "#3ddc97",
        down: "#ff5a7a",
    },
};
function read() {
    try {
        const v = localStorage.getItem(KEY);
        if (THEMES.some(([t]) => t === v))
            return v;
    }
    catch {
        /* storage blocked */
    }
    return DEFAULT;
}
let current = read();
export function applyTheme(t = current) {
    document.documentElement.dataset.theme = t;
    const bar = BAR[t];
    document
        .querySelector('meta[name="theme-color"]')
        ?.setAttribute("content", bar);
    document
        .querySelector('meta[name="color-scheme"]')
        ?.setAttribute("content", t === "light" ? "light" : "dark");
}
export function setTheme(t) {
    current = t;
    try {
        localStorage.setItem(KEY, t);
    }
    catch {
        /* ignore */
    }
    applyTheme(t);
    listeners.forEach((l) => l());
}
export const getTheme = () => current;
export function useTheme() {
    return useSyncExternalStore((l) => {
        listeners.add(l);
        return () => listeners.delete(l);
    }, () => current);
}
export const chartColors = (t) => CHART_COLORS[t];
