import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { Origin } from "../components/Origin";
import { qs, } from "../api";
import { Badge, Card, Empty, ErrorText, Tabs } from "../components/ui";
import { duration, fmt, pnlClass, signed, time } from "../format";
import { useQuery } from "../hooks";
import { navigate } from "../router";
const TABS = [
    ["orders", "Orders"],
    ["fills", "Fills"],
    ["closed", "Closed positions"],
    ["requests", "Requests"],
];
/** Local dates -> ISO bounds; `to` is inclusive (up to the end of that day). */
export function bounds(f) {
    const since = f.from
        ? new Date(`${f.from}T00:00:00`).toISOString()
        : undefined;
    let until;
    if (f.to) {
        const d = new Date(`${f.to}T00:00:00`);
        d.setDate(d.getDate() + 1);
        until = d.toISOString();
    }
    return { since, until };
}
export function History({ tab }) {
    const current = (TABS.find(([t]) => t === tab)?.[0] ?? "orders");
    const [f, setF] = useState({
        symbol: "",
        origin: "",
        from: "",
        to: "",
        state: "",
    });
    const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
    const b = bounds(f);
    const csv = `/export/trades.csv${qs({ since: b.since, until: b.until })}`;
    return (_jsxs(Card, { title: "History", actions: _jsx("a", { className: "button", href: csv, download: "trades.csv", children: "Export fills CSV" }), children: [_jsx(Tabs, { tabs: TABS, value: current, onChange: (t) => navigate(`/history/${t}`) }), _jsxs("div", { className: "filters row", children: [_jsx("input", { "aria-label": "Symbol filter", placeholder: "symbol", value: f.symbol, onChange: (e) => set("symbol", e.target.value.toUpperCase()) }), current !== "closed" && current !== "requests" && (_jsx("input", { "aria-label": "Origin filter", placeholder: "origin / strategy", value: f.origin, onChange: (e) => set("origin", e.target.value) })), _jsxs("label", { className: "inline", children: ["From", " ", _jsx("input", { type: "date", value: f.from, onChange: (e) => set("from", e.target.value) })] }), _jsxs("label", { className: "inline", children: ["To", " ", _jsx("input", { type: "date", value: f.to, onChange: (e) => set("to", e.target.value) })] }), current === "orders" && (_jsxs("select", { "aria-label": "State filter", value: f.state, onChange: (e) => set("state", e.target.value), children: [_jsx("option", { value: "", children: "any state" }), _jsx("option", { value: "closed", children: "filled (closed)" }), _jsx("option", { value: "cancelled", children: "cancelled" }), _jsx("option", { value: "open", children: "open" })] }))] }), current === "orders" && _jsx(OrdersTable, { f: f }), current === "fills" && _jsx(FillsTable, { f: f }), current === "closed" && _jsx(ClosedTable, { f: f }), current === "requests" && _jsx(Requests, { f: f })] }));
}
export function OrdersTable({ f }) {
    const b = bounds(f);
    const q = useQuery(`/orders/history${qs({ symbol: f.symbol, origin: f.origin, state: f.state, since: b.since, until: b.until, limit: 500 })}`, { topics: ["orders"] });
    if (q.error)
        return _jsx(ErrorText, { error: q.error });
    if (!q.data?.length)
        return _jsx(Empty, { children: "No orders." });
    return (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Created" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { children: "Type" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Limit" }), _jsx("th", { className: "num", children: "Avg fill" }), _jsx("th", { children: "State" }), _jsx("th", { children: "Reason" }), _jsx("th", { className: "num", children: "Fee paid" }), _jsx("th", { children: "Origin" })] }) }), _jsx("tbody", { children: q.data.map((o) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(o.created_at) }), _jsx("td", { children: o.symbol }), _jsx("td", { className: o.side === "buy" ? "pos" : "neg", children: o.side }), _jsx("td", { children: (o.stop_order_type ?? o.order_type).replace(/_/g, " ") }), _jsx("td", { className: "num", children: fmt(o.size, 0) }), _jsx("td", { className: "num", children: fmt(o.limit_price) }), _jsx("td", { className: "num", children: fmt(o.average_fill_price) }), _jsx("td", { children: o.state === "closed" ? "filled" : o.state }), _jsx("td", { className: "small", children: o.cancellation_reason ?? "" }), _jsx("td", { className: "num", children: fmt(o.paid_commission, 4) }), _jsx("td", { children: _jsx(Origin, { origin: o.origin }) })] }, o.id))) })] }) }));
}
export function FillsTable({ f }) {
    const b = bounds(f);
    const q = useQuery(`/fills${qs({ symbol: f.symbol, origin: f.origin, since: b.since, until: b.until, limit: 500 })}`, {
        topics: ["fills"],
    });
    if (q.error)
        return _jsx(ErrorText, { error: q.error });
    if (!q.data?.length)
        return _jsx(Empty, { children: "No fills." });
    return (_jsxs("div", { className: "scroll", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Price" }), _jsx("th", { children: "Role" }), _jsx("th", { className: "num", children: "Fee (est.)" }), _jsx("th", { className: "num", children: "Slippage vs mark" }), _jsx("th", { children: "Origin" })] }) }), _jsx("tbody", { children: q.data.map((x) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(x.ts) }), _jsx("td", { children: x.symbol }), _jsx("td", { className: x.side === "buy" ? "pos" : "neg", children: x.side }), _jsx("td", { className: "num", children: fmt(x.size, 0) }), _jsx("td", { className: "num", children: fmt(x.price) }), _jsxs("td", { children: [x.role, x.reason && x.reason !== "normal" && (_jsx(Badge, { kind: "critical", children: x.reason }))] }), _jsx("td", { className: "num", children: fmt(x.fee_est, 4) }), _jsx("td", { className: `num ${pnlClass(x.slippage === null ? null : -Number(x.slippage))}`, children: x.slippage === null
                                        ? "—"
                                        : `${signed(x.slippage)} (${Number(x.slippage_pct).toFixed(3)}%)` }), _jsx("td", { children: x.origin })] }, x.fill_id))) })] }), _jsx("p", { className: "muted small", children: "Delta's fill feed has no commission, so fees are estimated from the product's maker/taker rate; the fee actually paid per order is under Orders. Positive slippage = filled worse than the mark when the order was created." })] }));
}
function ClosedTable({ f }) {
    const b = bounds(f);
    const q = useQuery(`/positions/closed${qs({ symbol: f.symbol, since: b.since, until: b.until })}`, {
        topics: ["fills"],
    });
    if (q.error)
        return _jsx(ErrorText, { error: q.error });
    if (!q.data?.length)
        return _jsx(Empty, { children: "No closed positions." });
    const total = q.data.reduce((a, x) => a + Number(x.realized_pnl ?? 0), 0);
    return (_jsxs("div", { className: "scroll", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Closed" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { className: "num", children: "Max size" }), _jsx("th", { className: "num", children: "Entry" }), _jsx("th", { className: "num", children: "Exit" }), _jsx("th", { className: "num", children: "Realized (gross)" }), _jsx("th", { className: "num", children: "Funding" }), _jsx("th", { children: "Duration" })] }) }), _jsx("tbody", { children: q.data.map((x) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(x.closed_at) }), _jsx("td", { children: x.symbol }), _jsx("td", { children: x.side }), _jsx("td", { className: "num", children: fmt(x.size, 0) }), _jsx("td", { className: "num", children: fmt(x.entry_price) }), _jsx("td", { className: "num", children: fmt(x.exit_price) }), _jsx("td", { className: `num ${pnlClass(x.realized_pnl)}`, children: signed(x.realized_pnl) }), _jsx("td", { className: "num", children: x.funding === null ? "n/a" : fmt(x.funding) }), _jsx("td", { children: duration(x.duration_s) })] }, `${x.symbol}-${x.closed_at}`))) }), _jsx("tfoot", { children: _jsxs("tr", { children: [_jsx("td", { colSpan: 6, children: "Total" }), _jsx("td", { className: `num ${pnlClass(total)}`, children: signed(total) }), _jsx("td", { colSpan: 2 })] }) })] }), _jsx("p", { className: "muted small", children: "Realized PnL is gross of fees; funding payments are not tracked yet." })] }));
}
function Requests({ f }) {
    const [status, setStatus] = useState("");
    const q = useQuery(`/intents${qs({ status, limit: 300 })}`, {
        topics: ["intents"],
    });
    const b = bounds(f);
    const rows = (q.data ?? []).filter((r) => (!f.symbol || r.symbol === f.symbol) &&
        (!b.since || r.created_at >= b.since) &&
        (!b.until || r.created_at < b.until));
    return (_jsxs(_Fragment, { children: [_jsxs("select", { "aria-label": "Status filter", value: status, onChange: (e) => setStatus(e.target.value), children: [_jsx("option", { value: "", children: "any status" }), [
                        "rejected",
                        "done",
                        "failed",
                        "unknown",
                        "pending_risk",
                        "approved",
                        "submitting",
                    ].map((s) => (_jsx("option", { children: s }, s)))] }), _jsx(ErrorText, { error: q.error }), rows.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "Origin" }), _jsx("th", { children: "Action" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Params" }), _jsx("th", { children: "Status" }), _jsx("th", { children: "Reason / error" })] }) }), _jsx("tbody", { children: rows.map((r) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(r.created_at) }), _jsx("td", { children: r.origin }), _jsx("td", { children: r.action }), _jsx("td", { children: r.symbol ?? "" }), _jsx("td", { className: "small mono", children: JSON.stringify(r.params) }), _jsx("td", { children: _jsx(Badge, { kind: r.status === "done"
                                                ? "ok"
                                                : r.status === "rejected" || r.status === "failed"
                                                    ? "critical"
                                                    : "info", children: r.status }) }), _jsx("td", { className: "small", children: r.reject_reason ?? r.error ?? "" })] }, r.id))) })] }) })) : (_jsx(Empty, { children: "No requests." }))] }));
}
