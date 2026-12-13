import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { Fragment, useState } from "react";
import { qs } from "../api";
import { Card, Empty, ErrorText } from "../components/ui";
import { time } from "../format";
import { useDebounced, useQuery } from "../hooks";
export function Audit() {
    const [action, setAction] = useState("");
    const debounced = useDebounced(action, 400);
    const q = useQuery(`/audit${qs({ action: debounced, limit: 500 })}`);
    const [open, setOpen] = useState(null);
    return (_jsxs(Card, { title: "Audit log", children: [_jsx("p", { className: "muted", children: "Append-only: every change, login and export. Click a row for details." }), _jsxs("div", { className: "row", children: [_jsx("input", { "aria-label": "Action prefix", placeholder: "action prefix, e.g. api. or auth.", value: action, onChange: (e) => setAction(e.target.value) }), _jsx("button", { onClick: q.reload, children: "Refresh" })] }), _jsx(ErrorText, { error: q.error }), q.data?.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "Actor" }), _jsx("th", { children: "Action" }), _jsx("th", { children: "Target" }), _jsx("th", { children: "IP" })] }) }), _jsx("tbody", { children: q.data.map((r) => (_jsxs(Fragment, { children: [_jsxs("tr", { className: "clickable", onClick: () => setOpen(open === r.id ? null : r.id), children: [_jsx("td", { className: "small", children: time(r.ts) }), _jsx("td", { children: r.actor }), _jsx("td", { children: r.action }), _jsx("td", { className: "small mono", children: r.target ?? "" }), _jsx("td", { className: "small", children: String(r.details?.ip ?? "") })] }), open === r.id && (_jsx("tr", { children: _jsx("td", { colSpan: 5, children: _jsx("pre", { className: "mono small", children: JSON.stringify({ before: r.before, after: r.after, details: r.details }, null, 2) }) }) }))] }, r.id))) })] }) })) : (_jsx(Empty, { children: "No entries." }))] }));
}
