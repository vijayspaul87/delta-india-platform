import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useEffect, useRef, useState, useSyncExternalStore, } from "react";
export function Modal({ title, children, onClose, danger, }) {
    useEffect(() => {
        const onKey = (e) => e.key === "Escape" && onClose?.();
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [onClose]);
    return (_jsx("div", { className: "overlay", onMouseDown: (e) => e.target === e.currentTarget && onClose?.(), children: _jsxs("div", { className: `modal${danger ? " danger" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title, children: [_jsx("h2", { children: title }), children] }) }));
}
export function ErrorText({ error }) {
    return error ? (_jsx("p", { className: "error", role: "alert", children: error })) : null;
}
export function Badge({ kind, children, }) {
    return _jsx("span", { className: `badge ${kind ?? ""}`, children: children });
}
export function Card({ title, children, actions, }) {
    return (_jsxs("section", { className: "card", children: [(title || actions) && (_jsxs("header", { children: [title && _jsx("h3", { children: title }), actions && _jsx("div", { className: "actions", children: actions })] })), children] }));
}
export function Empty({ children }) {
    return _jsx("p", { className: "muted empty", children: children });
}
export function Tabs({ tabs, value, onChange, }) {
    return (_jsx("div", { className: "tabs", role: "tablist", children: tabs.map(([v, label]) => (_jsx("button", { role: "tab", "aria-selected": v === value, className: v === value ? "on" : "", onClick: () => onChange(v), children: label }, v))) }));
}
let toasts = [];
let nextId = 1;
const toastListeners = new Set();
export function toast(kind, text, ms = 6000) {
    const t = { id: nextId++, kind, text };
    toasts = [...toasts.slice(-4), t];
    toastListeners.forEach((l) => l());
    setTimeout(() => dismiss(t.id), ms);
}
function dismiss(id) {
    toasts = toasts.filter((t) => t.id !== id);
    toastListeners.forEach((l) => l());
}
export function Toasts() {
    const list = useSyncExternalStore((cb) => {
        toastListeners.add(cb);
        return () => toastListeners.delete(cb);
    }, () => toasts);
    return (_jsx("div", { className: "toasts", "aria-live": "polite", children: list.map((t) => (_jsx("div", { className: `toast ${t.kind}`, onClick: () => dismiss(t.id), children: t.text }, t.id))) }));
}
/** A button that opens a small panel under it; closes on outside click or Escape. `children`
 * may be a function that gets `close` (to close after picking something). */
export function Dropdown({ label, children, className = "", testId, }) {
    const [open, setOpen] = useState(false);
    const ref = useRef(null);
    useEffect(() => {
        if (!open)
            return;
        const onDown = (e) => {
            if (ref.current && !ref.current.contains(e.target))
                setOpen(false);
        };
        const onKey = (e) => {
            if (e.key === "Escape")
                setOpen(false);
        };
        document.addEventListener("pointerdown", onDown);
        document.addEventListener("keydown", onKey);
        return () => {
            document.removeEventListener("pointerdown", onDown);
            document.removeEventListener("keydown", onKey);
        };
    }, [open]);
    const close = () => setOpen(false);
    return (_jsxs("div", { className: `dropdown ${className}`, ref: ref, children: [_jsxs("button", { type: "button", className: `dropdown-btn ${open ? "on" : ""}`, "aria-expanded": open, onClick: () => setOpen((o) => !o), "data-testid": testId, children: [label, " ", _jsx("span", { "aria-hidden": "true", children: "\u25BE" })] }), open && (_jsx("div", { className: "dropdown-panel", children: typeof children === "function" ? children(close) : children }))] }));
}
