import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { toBody } from "./toBody";

export function Modal({
  title,
  children,
  onClose,
  danger,
}: {
  title: string;
  children: ReactNode;
  onClose?: () => void;
  danger?: boolean;
}) {
  // before it is drawn: Escape works from the first moment it is on the screen
  useLayoutEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return toBody(
    <div
      className="overlay"
      onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}
    >
      <div
        className={`modal${danger ? " danger" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <h2>{title}</h2>
        {children}
      </div>
    </div>,
  );
}

export function ErrorText({ error }: { error: string | null | undefined }) {
  return error ? (
    <p className="error" role="alert">
      {error}
    </p>
  ) : null;
}

export function Badge({
  kind,
  children,
}: {
  kind?: string;
  children: ReactNode;
}) {
  return <span className={`badge ${kind ?? ""}`}>{children}</span>;
}

export function Card({
  title,
  children,
  actions,
  stacked = false,
}: {
  title?: string;
  children: ReactNode;
  actions?: ReactNode;
  /** the actions on their own line under the title (several filters) */
  stacked?: boolean;
}) {
  return (
    <section className="card">
      {(title || actions) && (
        <header className={stacked ? "stacked" : undefined}>
          {title && <h3>{title}</h3>}
          {actions && <div className="actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="muted empty">{children}</p>;
}

/** What a list says when it has no rows to draw. "None" only when the server said so: a list that
 * failed to load, or is still loading, must never read as empty. */
export function NoRows({
  q,
  what,
  children,
}: {
  q: { data: unknown; error: string | null; reload: () => void };
  /** "your positions": reads after "Couldn't load" */
  what: string;
  children: ReactNode;
}) {
  if (q.data !== undefined) return <Empty>{children}</Empty>;
  if (!q.error) return <Empty>Loading…</Empty>;
  return (
    <p className="load-failed" role="alert">
      Couldn't load {what}. This does not mean there are none.{" "}
      <button type="button" className="small" onClick={q.reload}>
        Try again
      </button>
    </p>
  );
}

/** Over a list whose refresh failed: the rows are the last good answer. */
export function OldRows({ q, what }: { q: { data: unknown; error: string | null }; what: string }) {
  return q.error && q.data !== undefined ? (
    <p className="load-failed" role="alert">
      Couldn't refresh {what}: this is the last answer.
    </p>
  ) : null;
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: readonly (readonly [T, string])[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([v, label]) => (
        <button
          key={v}
          role="tab"
          aria-selected={v === value}
          className={v === value ? "on" : ""}
          onClick={() => onChange(v)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ toasts

export interface Toast {
  id: number;
  kind: "ok" | "info" | "warn" | "error";
  text: string;
  key?: string;
}
let toasts: Toast[] = [];
let nextId = 1;
const toastListeners = new Set<() => void>();

/** A message for a few seconds. With `key`, it replaces the previous one with that key
 * (e.g. one chart-layer note at a time, not a stack). */
export function toast(
  kind: Toast["kind"],
  text: string,
  ms = 6000,
  key?: string,
): void {
  const t = { id: nextId++, kind, text, key };
  toasts = [...toasts.filter((x) => !key || x.key !== key).slice(-4), t];
  toastListeners.forEach((l) => l());
  setTimeout(() => dismiss(t.id), ms);
}

function dismiss(id: number) {
  toasts = toasts.filter((t) => t.id !== id);
  toastListeners.forEach((l) => l());
}

export function Toasts() {
  const list = useSyncExternalStore(
    (cb) => {
      toastListeners.add(cb);
      return () => toastListeners.delete(cb);
    },
    () => toasts,
  );
  return (
    <div className="toasts" aria-live="polite">
      {list.map((t) => (
        <div
          key={t.id}
          className={`toast ${t.kind}`}
          onClick={() => dismiss(t.id)}
        >
          {t.text}
        </div>
      ))}
    </div>
  );
}

/** A button that opens a small panel under it; closes on outside click or Escape. `children`
 * may be a function that gets `close` (to close after picking something). */
export function Dropdown({
  label,
  children,
  className = "",
  testId,
}: {
  label: ReactNode;
  children: ReactNode | ((close: () => void) => ReactNode);
  className?: string;
  testId?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const close = () => setOpen(false);
  return (
    <div className={`dropdown ${className}`} ref={ref}>
      <button
        type="button"
        className={`dropdown-btn ${open ? "on" : ""}`}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        data-testid={testId}
      >
        {label} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="dropdown-panel">
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </div>
  );
}
