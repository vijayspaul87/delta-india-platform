// Light / dark theme: a data-theme attribute on <html> switches the CSS variables; charts read
// their colours from chartColors(). Black is the default; the choice is kept in this browser.
import { useSyncExternalStore } from "react";

export type Theme =
  | "black"
  | "dark"
  | "aurora"
  | "ocean"
  | "sunset"
  | "light"
  | "neural"
  | "soft"
  | "compact"
  | "paper"
  | "astral-nebula"
  | "astral-solar"
  | "astral-pulsar"
  | "astral-day";
export const THEMES: [Theme, string][] = [
  ["black", "Black"],
  ["dark", "Dark"],
  ["aurora", "Aurora"],
  ["ocean", "Ocean"],
  ["sunset", "Sunset"],
  ["light", "Light"],
  ["neural", "Neural (HUD look)"],
  ["soft", "Soft (rounded look)"],
  ["compact", "Compact (terminal look)"],
  ["paper", "Paper (editorial look)"],
  ["astral-nebula", "Astral Nebula (HUD, magenta)"],
  ["astral-solar", "Astral Solar (HUD, amber)"],
  ["astral-pulsar", "Astral Pulsar (HUD, lime)"],
  ["astral-day", "Astral Daylight (HUD, for sunlight)"],
];
/** Themes with the HUD shapes (glass panels, corner brackets, mono labels): data-look="hud". */
export const HUD_THEMES: Theme[] = ["neural", "astral-nebula", "astral-solar", "astral-pulsar", "astral-day"];
/** Themes with a light background (light inputs, dark text). */
export const LIGHT_THEMES: Theme[] = ["light", "soft", "paper", "astral-day"];
export const isLight = (t: Theme): boolean => LIGHT_THEMES.includes(t);
const DEFAULT: Theme = "black";
const BAR: Record<Theme, string> = {
  black: "#000000",
  dark: "#151c26",
  aurora: "#0d1023",
  ocean: "#04141d",
  sunset: "#1a0e1d",
  light: "#f3f5f9",
  neural: "#05080d",
  soft: "#eceff3",
  compact: "#15181b",
  paper: "#fffdf8",
  "astral-nebula": "#0a0514",
  "astral-solar": "#0d0704",
  "astral-pulsar": "#030b08",
  "astral-day": "#f4f4ef",
};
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
  neural: {
    bg: "#070c13",
    text: "#bfeaf7",
    grid: "#0e1a26",
    border: "#16384a",
    mid: "#3f6b7c",
    up: "#3dffb0",
    down: "#ff4d7d",
  },
  soft: {
    bg: "#f6f8fa",
    text: "#4a525e",
    grid: "#e6eaf0",
    border: "#d9dee6",
    mid: "#a2aab6",
    up: "#1f9d74",
    down: "#e0525a",
  },
  compact: {
    bg: "#181b1f",
    text: "#c3c8cf",
    grid: "#22262b",
    border: "#2a2f36",
    mid: "#5f6670",
    up: "#26c281",
    down: "#f0525c",
  },
  paper: {
    bg: "#fffdf8",
    text: "#4a4237",
    grid: "#f1ece1",
    border: "#e0d9cb",
    mid: "#aca291",
    up: "#2b7a52",
    down: "#b8433a",
  },
  "astral-nebula": {
    bg: "#0d0619",
    text: "#f3d9ff",
    grid: "#1d0f2e",
    border: "#3a1d52",
    mid: "#7a5a92",
    up: "#3dffb0",
    down: "#ff4d6a",
  },
  "astral-solar": {
    bg: "#110906",
    text: "#ffe6c4",
    grid: "#24140a",
    border: "#4a2c12",
    mid: "#8a6648",
    up: "#4dff9a",
    down: "#ff4d5e",
  },
  "astral-pulsar": {
    bg: "#04100b",
    text: "#d4ffde",
    grid: "#0c2118",
    border: "#1a4030",
    mid: "#4f7a64",
    up: "#7cff4f",
    down: "#ff4d7d",
  },
  // sunlight: white plot, dark text and lines, deep green / red candles
  "astral-day": {
    bg: "#ffffff",
    text: "#070a10",
    grid: "#e2e2da",
    border: "#1b2433",
    mid: "#5a6372",
    up: "#005c30",
    down: "#a3001f",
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
} as const;

function read(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    if (THEMES.some(([t]) => t === v)) return v as Theme;
  } catch {
    /* storage blocked */
  }
  return DEFAULT;
}

let current: Theme = read();

export function applyTheme(t: Theme = current): void {
  document.documentElement.dataset.theme = t;
  document.documentElement.dataset.tone = isLight(t) ? "light" : "dark";
  if (HUD_THEMES.includes(t)) document.documentElement.dataset.look = "hud";
  else delete document.documentElement.dataset.look;
  const bar = BAR[t];
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", bar);
  document
    .querySelector('meta[name="color-scheme"]')
    ?.setAttribute("content", isLight(t) ? "light" : "dark");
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
