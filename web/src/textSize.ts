// Text size: one factor for every text in the app. The style sheets multiply their sizes by
// --fs (font-size: calc(12px * var(--fs, 1))), the chart's own drawing reads textScale(). Only
// the text grows: positions on the chart stay exact, unlike with the browser's zoom. Kept on
// this device, like the theme; other open tabs (the full-screen chart) follow at once.
import { useSyncExternalStore } from "react";

export const TEXT_SIZES: [number, string][] = [
  [1, "Normal"],
  [1.15, "Large"],
  [1.3, "Larger"],
  [1.45, "Largest"],
];
export const TEXT_KEY = "ta.text.size";

const listeners = new Set<() => void>();

function read(): number {
  try {
    const v = Number(localStorage.getItem(TEXT_KEY));
    if (TEXT_SIZES.some(([s]) => s === v)) return v;
  } catch {
    /* storage blocked */
  }
  return 1;
}

let current = read();

export function applyTextSize(s: number = current): void {
  current = s;
  document.documentElement.style.setProperty("--fs", String(s));
  if (s > 1) document.documentElement.dataset.text = "big";
  else delete document.documentElement.dataset.text;
  listeners.forEach((l) => l());
}

export function setTextSize(s: number): void {
  try {
    localStorage.setItem(TEXT_KEY, String(s));
  } catch {
    /* ignore */
  }
  applyTextSize(s);
}

/** One step bigger (1) or smaller (-1), or back to normal (0). */
export function stepTextSize(by: -1 | 0 | 1): void {
  const i = TEXT_SIZES.findIndex(([s]) => s === current);
  const to = by === 0 ? 0 : Math.max(0, Math.min(TEXT_SIZES.length - 1, i + by));
  setTextSize(TEXT_SIZES[to]![0]);
}

export const textScale = (): number => current;

export function useTextSize(): number {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => current,
  );
}

if (typeof window !== "undefined")
  window.addEventListener("storage", (e) => {
    if (e.key === TEXT_KEY) applyTextSize(read());
  });
