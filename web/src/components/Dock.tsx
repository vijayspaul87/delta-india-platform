// One small button in the bottom corner of every page (left on a computer, right on a phone): tap it and Explain (on a chart), Ask and
// the AI usage pop out above it; pick one, tap elsewhere or press Escape and they tuck away
// again, so nothing covers the chart. The Explain and Ask windows themselves stay open until
// closed. A chart on the page says which one it is (setDockChart); without one, Ask is a
// general question to Jarvis.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { usePath } from "../router";
import { AiSpend } from "./AiSpend";
import { ChartChat } from "./ChartChat";
import { ChartStory } from "./ChartStory";

export type DockChart = { symbol: string; res: string };

let chart: DockChart | null = null;
const listeners = new Set<() => void>();
export function setDockChart(c: DockChart | null): void {
  chart = c;
  listeners.forEach((l) => l());
}
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};

/** Where the button sits: in the corner under the price scale on a full-screen chart, above
 * a phone's Short / Long buttons where a page has them, else just the corner. */
export function dockPlace(path: string): "corner" | "multi" | "bar" | "page" | null {
  if (path.startsWith("/jarvis")) return null; // the whole page is Jarvis
  if (path.startsWith("/chart/")) return "corner";
  if (path === "/multichart/full") return "multi";
  if (path.startsWith("/trade") || path.startsWith("/multichart")) return "bar";
  return "page";
}

export function Dock() {
  const path = usePath();
  const c = useSyncExternalStore(subscribe, () => chart);
  const [openOn, setOpenOn] = useState<string | null>(null); // the page it was opened on
  const open = openOn === path;
  const tuck = () => setOpenOn(null);
  const box = useRef<HTMLDivElement>(null);
  const place = dockPlace(path);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpenOn(null);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpenOn(null);
    document.addEventListener("pointerdown", away);
    window.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", away);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  if (!place) return null;
  return (
    <div ref={box} className={`dock dock-${place}`} data-testid="dock">
      {open && <AiSpend floating />}
      {c && <ChartStory symbol={c.symbol} res={c.res} launch={open} onLaunch={tuck} />}
      <ChartChat chart={c} launch={open} onLaunch={tuck} />
      <button
        type="button"
        className="dock-btn"
        aria-label={open ? "Hide the Jarvis buttons" : "Show the Jarvis buttons"}
        aria-expanded={open}
        title={c ? "Explain this chart, ask Jarvis, AI usage" : "Ask Jarvis, AI usage"}
        onClick={() => setOpenOn(open ? null : path)}
      >
        {open ? "×" : "💬"}
      </button>
    </div>
  );
}
