// Where the pop-out Ask button (Dock.tsx) sits on a computer: beside the time in the page's top
// bar. Phones have no room there: the button stays in the bottom right corner.
import { useSyncExternalStore } from "react";

let slot: HTMLElement | null = null;
const listeners = new Set<() => void>();
const setSlot = (el: HTMLElement | null) => {
  slot = el;
  listeners.forEach((l) => l());
};

export function DockSlot() {
  return <span className="dock-slot" ref={setSlot} />;
}

const WIDE = "(min-width: 801px) and (min-height: 501px)";
const subscribe = (l: () => void) => {
  const mq = window.matchMedia?.(WIDE);
  listeners.add(l);
  mq?.addEventListener("change", l);
  return () => {
    listeners.delete(l);
    mq?.removeEventListener("change", l);
  };
};

/** The top bar's place for the button; "corner" on a phone; null while the top bar is not up
 * yet (the button waits for it rather than jumping there from the corner). */
export function useDockSlot(): HTMLElement | "corner" | null {
  return useSyncExternalStore(subscribe, () =>
    window.matchMedia?.(WIDE).matches ? slot : "corner",
  );
}
