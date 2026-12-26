import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { toBody } from "./toBody";

/**
 * The full-screen chart's icon rail (left): short forms with the full name in a tooltip on
 * hover, and small menus that fly out to the right. Tooltips and menus are `position: fixed`,
 * placed from the button's box and drawn on the page itself (toBody), so neither the rail's scroll
 * box nor a blurred card clips or shifts them.
 */
export function ChartRail({
  children,
  testId,
}: {
  children: ReactNode;
  testId?: string;
}) {
  const [tip, setTip] = useState<{ text: string; x: number; y: number } | null>(null);
  const show = (target: EventTarget | null) => {
    const el = (target as HTMLElement | null)?.closest?.("[data-tip]");
    // a button with a menu names itself in the menu's heading instead
    if (!el || el.closest(".rail-fly")) return setTip(null);
    const r = el.getBoundingClientRect();
    setTip({ text: el.getAttribute("data-tip") ?? "", x: r.right + 8, y: r.top + r.height / 2 });
  };
  return (
    <nav
      className="chart-rail"
      aria-label="Chart tools"
      data-testid={testId}
      onPointerOver={(e) => (e.pointerType === "mouse" ? show(e.target) : setTip(null))}
      onMouseLeave={() => setTip(null)}
      onFocus={(e) => ((e.target as HTMLElement).matches?.(":focus-visible") ? show(e.target) : null)}
      onBlur={() => setTip(null)}
      onScroll={() => setTip(null)}
    >
      {children}
      {tip && toBody(
        <span className="rail-tip" role="tooltip" style={{ left: tip.x, top: tip.y }}>
          {tip.text}
        </span>,
      )}
    </nav>
  );
}

/** A rail button with a menu flying out to its right: opens on hover or a click (a click never
 * closes it: the hover that came first has opened it already), closes on leaving it, a pick
 * (items' clicks bubble here), Esc or a click elsewhere. */
export function RailFly({
  label,
  tip,
  content,
  className = "",
  menuLabel,
  menuClass = "",
  children,
}: {
  label: string;
  tip: string;
  content: ReactNode;
  className?: string;
  menuLabel: string;
  menuClass?: string;
  children: ReactNode;
}) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  // opened by a click it stays open until a pick, a click elsewhere or Escape; opened by hover
  // it closes a moment after the mouse leaves (so crossing to the menu never closes it)
  const pinned = useRef(false);
  const leave = useRef<ReturnType<typeof setTimeout> | null>(null);
  const keep = () => {
    if (leave.current) clearTimeout(leave.current);
    leave.current = null;
  };
  const close = () => {
    keep();
    pinned.current = false;
    setAt(null);
  };
  const open = () => {
    keep();
    const r = btn.current?.getBoundingClientRect();
    if (r) setAt({ x: r.right, y: r.top });
  };
  const onLeave = () => {
    if (pinned.current) return;
    keep();
    leave.current = setTimeout(() => setAt(null), 400);
  };
  useEffect(() => keep, []);
  // a long list near the bottom of the window moves up to fit
  useLayoutEffect(() => {
    const m = menu.current;
    if (!at || !m) return;
    const top = Math.max(8, Math.min(at.y, window.innerHeight - m.offsetHeight - 8));
    m.style.top = `${top}px`;
  }, [at]);
  useEffect(() => {
    if (!at) return;
    const shut = () => {
      pinned.current = false;
      setAt(null);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && shut();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !menu.current?.contains(t)) shut();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onDown);
    };
  }, [at]);
  return (
    <div className="rail-fly" ref={box} onMouseEnter={open} onMouseLeave={onLeave}>
      <button
        ref={btn}
        type="button"
        className={`rail-btn ${className}`}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={!!at}
        onClick={() => {
          pinned.current = true;
          open();
        }}
      >
        {content}
      </button>
      {at && toBody(
        <div
          ref={menu}
          className={`rail-menu open ${menuClass}`}
          role="menu"
          aria-label={menuLabel}
          style={{ left: at.x, top: at.y }}
          onClick={(e) => {
            if ((e.target as HTMLElement).closest("button")) close();
          }}
        >
          <div className="rail-menu-h">{tip}</div>
          {children}
        </div>,
      )}
    </div>
  );
}
