// One small button on every page (beside the time on a computer, bottom right on a phone). On a
// page without a chart it opens the Ask window at once (a menu would hold only a second Ask). On
// a chart, Explain and Ask (and the AI usage, unless the page shows it already) pop out; pick one, tap elsewhere or press Escape and they tuck away
// again, so nothing covers the chart. The Explain and Ask windows themselves stay open until
// closed. A chart on the page says which one it is (setDockChart); without one, Ask is a
// general question to Jarvis.
import { type CSSProperties, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { usePath } from "../router";
import { AiSpend } from "./AiSpend";
import { ChartChat } from "./ChartChat";
import { ChartStory } from "./ChartStory";
import { useDockSlot } from "./DockSlot";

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

const pageShowsUsage = () =>
  [...document.querySelectorAll(".ai-spend:not(.floating)")].some((e) => e.getClientRects().length > 0);

export function Dock() {
  const path = usePath();
  const c = useSyncExternalStore(subscribe, () => chart);
  const [openOn, setOpenOn] = useState<string | null>(null); // the page it was opened on
  const open = openOn === path;
  const tuck = () => setOpenOn(null);
  const box = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const where = useDockSlot();
  const corner = where === "corner";
  const [at, setAt] = useState<CSSProperties>({}); // under the button in the top bar
  const place = dockPlace(path);
  const chat = useRef<((from: DOMRect) => void) | null>(null);
  const [usage, setUsage] = useState(false); // the page shows no AI usage of its own

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !btn.current?.contains(t)) setOpenOn(null);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpenOn(null);
    document.addEventListener("pointerdown", away);
    window.addEventListener("keydown", esc);
    // the page's own pill can load, or the window change width, after the button was tapped
    const again = window.setInterval(() => setUsage(!pageShowsUsage()), 300);
    return () => {
      document.removeEventListener("pointerdown", away);
      window.removeEventListener("keydown", esc);
      window.clearInterval(again);
    };
  }, [open]);

  if (!place) return null;
  const toggle = () => {
    const r = btn.current?.getBoundingClientRect();
    if (!c && r) return chat.current?.(r);
    setUsage(!pageShowsUsage());
    if (r)
      setAt({
        "--dock-top": `${Math.round(r.bottom + 6)}px`,
        "--dock-right": `${Math.round(window.innerWidth - r.right)}px`,
      } as CSSProperties);
    setOpenOn(open ? null : path);
  };
  const button = (
    <button
      ref={btn}
      type="button"
      className={`dock-btn${corner ? "" : " primary dock-btn-top"}`}
      aria-label={!c ? "Ask Jarvis" : open ? "Hide the Jarvis buttons" : "Show the Jarvis buttons"}
      aria-expanded={c ? open : undefined}
      title={c ? "Explain this chart, ask Jarvis, AI usage" : "Ask Jarvis"}
      onClick={toggle}
    >
      {!corner ? (c ? "💬 Ask ▾" : "💬 Ask") : open ? "×" : "💬"}
    </button>
  );
  return (
    <div
      ref={box}
      className={`dock ${corner ? `dock-${place}` : "dock-top"}`}
      style={corner ? undefined : at}
      data-testid="dock"
    >
      {c && open && usage && <AiSpend floating />}
      {c && <ChartStory symbol={c.symbol} res={c.res} launch={open} onLaunch={tuck} />}
      <ChartChat chart={c} launch={!!c && open} onLaunch={tuck} toggle={chat} />
      {where === "corner" ? button : where && createPortal(button, where)}
    </div>
  );
}
