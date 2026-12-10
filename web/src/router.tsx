// A minimal client-side router for /app/* (no dependency): history API + a path store.
import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent } from "react";

export const BASE = "/app";
const listeners = new Set<() => void>();

function current(): string {
  const p = window.location.pathname;
  const rest = p.startsWith(BASE) ? p.slice(BASE.length) : p;
  return rest.replace(/\/+$/, "") || "/";
}

export function navigate(to: string, replace = false): void {
  const url = BASE + (to === "/" ? "/" : to);
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
  listeners.forEach((l) => l());
}

window.addEventListener("popstate", () => listeners.forEach((l) => l()));

export function usePath(): string {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    current,
  );
}

/** Match "/history/:tab" against "/history/fills" -> { tab: "fills" }. */
export function match(pattern: string, path: string): Record<string, string> | null {
  const a = pattern.split("/").filter(Boolean);
  const b = path.split("/").filter(Boolean);
  if (a.length !== b.length && !(a.length === b.length + 1 && a[a.length - 1]?.endsWith("?"))) return null;
  const out: Record<string, string> = {};
  for (let i = 0; i < a.length; i++) {
    const seg = a[i] as string;
    const val = b[i];
    if (seg.startsWith(":")) {
      if (val !== undefined) out[seg.slice(1).replace(/\?$/, "")] = decodeURIComponent(val);
    } else if (seg !== val) return null;
  }
  return out;
}

export function Link({ to, ...rest }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  const onClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
    rest.onClick?.(e);
  };
  return <a href={BASE + to} {...rest} onClick={onClick} />;
}
