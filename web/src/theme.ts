// Light / dark theme: a data-theme attribute on <html> switches the CSS variables; charts read
// their colours from chartColors(). Light is the default; the choice is kept in this browser.
import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark" | "aurora";
export const THEMES: [Theme, string][] = [
  ["light", "Light"],
  ["dark", "Dark"],
  ["aurora", "Aurora"],
];
const KEY = "ta.theme";
const listeners = new Set<() => void>();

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
} as const;

function read(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark" || v === "aurora") return v;
  } catch {
    /* storage blocked */
  }
  return "light";
}

let current: Theme = read();

export function applyTheme(t: Theme = current): void {
  document.documentElement.dataset.theme = t;
  const bar = { light: "#f3f5f9", dark: "#151c26", aurora: "#0d1023" }[t];
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", bar);
  document
    .querySelector('meta[name="color-scheme"]')
    ?.setAttribute("content", t === "light" ? "light" : "dark");
}

export function setTheme(t: Theme): void {
  current = t;
  try {
    localStorage.setItem(KEY, t);
  } catch {
    /* ignore */
  }
  applyTheme(t);
  listeners.forEach((l) => l());
}

export const getTheme = (): Theme => current;

export function useTheme(): Theme {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => current,
  );
}

export const chartColors = (t: Theme) => CHART_COLORS[t];
