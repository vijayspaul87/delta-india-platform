import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useEffect, useState } from "react";
import { live } from "../stream";
import { safeLink } from "./MarketNews";
const MAX = 4;
/** Alerts that always pop up: macro releases (CPI, FOMC ...) and BTC fast moves. */
const POP_KINDS = ["econ.event", "btc.move"];
/** Which live alerts interrupt you: every critical alert, critical news, calendar and BTC moves. */
export function toUrgent(e, now = Date.now()) {
    if (e.stream !== "alerts")
        return null;
    const d = e.data;
    const critical = d.severity === "critical" || (e.kind === "news.major" && d.critical === true) || POP_KINDS.includes(e.kind);
    if (!critical)
        return null;
    const title = String(d.title ?? e.kind).replace(/^(Crypto|Forex|World): /, "");
    const body = e.kind === "econ.event"
        ? `${String(d.events ?? "")} ${String(d.note ?? "")}`.trim()
        : e.kind === "btc.move"
            ? `From ${String(d.from ?? "?")} to ${String(d.price ?? "?")}`
            : e.kind === "news.major"
                ? `${String(d.source ?? "")} · ${String(d.topic ?? "")} · why: ${String(d.why ?? "")}`
                : Object.entries(d)
                    .filter(([k, v]) => !["severity", "title", "agent", "mm_actions", "link"].includes(k) && v != null && typeof v !== "object")
                    .slice(0, 4)
                    .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
                    .join(" · ");
    return {
        id: `${e.kind}:${now}:${Math.random().toString(36).slice(2, 7)}`,
        kind: e.kind,
        title: e.kind === "news.major" ? `News: ${title}` : title,
        body,
        link: typeof d.link === "string" ? safeLink(d.link) : undefined,
        at: now,
    };
}
/** Pop-ups for urgent things (critical alerts, critical news); they stay until dismissed. */
export function UrgentPopups() {
    const [items, setItems] = useState([]);
    useEffect(() => live.onEvent((e) => {
        const u = toUrgent(e);
        if (u)
            setItems((xs) => [u, ...xs].slice(0, MAX));
    }), []);
    if (!items.length)
        return null;
    return (_jsxs("div", { className: "urgent", role: "alertdialog", "aria-label": "Urgent", children: [items.map((u) => (_jsxs("div", { className: "urgent-item", children: [_jsxs("div", { className: "urgent-head", children: [_jsx("b", { children: u.title }), _jsx("button", { className: "small", "aria-label": "Dismiss", onClick: () => setItems((xs) => xs.filter((x) => x.id !== u.id)), children: "\u00D7" })] }), u.body && _jsx("div", { className: "small", children: u.body }), _jsxs("div", { className: "muted small", children: [new Date(u.at).toLocaleTimeString(), u.link && (_jsxs(_Fragment, { children: [" · ", _jsx("a", { href: u.link, target: "_blank", rel: "noopener noreferrer", children: "Open" })] }))] })] }, u.id))), items.length > 1 && (_jsx("button", { className: "small", onClick: () => setItems([]), children: "Dismiss all" }))] }));
}
