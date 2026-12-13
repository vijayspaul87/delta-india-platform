import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { Origin } from "../components/Origin";
import { del, patch } from "../api";
import { Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { fmt, price, time } from "../format";
import { useAction, useQuery } from "../hooks";
function report(what, r) {
    const bad = r.status === "rejected" || r.status === "failed";
    toast(bad ? "error" : r.status === "done" ? "ok" : "info", `${what}: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}${r.error ? ` (${r.error})` : ""}`);
}
export function Orders() {
    const orders = useQuery("/orders/open", { topics: ["orders"], pollMs: 15_000 });
    const products = useQuery("/market/products");
    const [edit, setEdit] = useState(null);
    const [cancelAll, setCancelAll] = useState(false);
    const a = useAction();
    const tick = (s) => products.data?.find((p) => p.symbol === s)?.tick_size;
    const cancel = (o) => a.run(async () => report(`Cancel #${o.id}`, await del(`/orders/${o.id}?symbol=${encodeURIComponent(o.symbol)}&wait_s=8`)));
    return (_jsxs(Card, { title: "Open orders", actions: orders.data?.length ? (_jsx("button", { className: "danger", onClick: () => setCancelAll(true), children: "Cancel all" })) : undefined, children: [_jsx(ErrorText, { error: orders.error ?? a.error }), orders.data?.length ? (_jsxs("div", { className: "scroll", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { children: "Type" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Unfilled" }), _jsx("th", { className: "num", children: "Limit" }), _jsx("th", { className: "num", children: "Trigger" }), _jsx("th", { children: "Flags" }), _jsx("th", { children: "Origin" }), _jsx("th", { children: "Created" }), _jsx("th", {})] }) }), _jsx("tbody", { children: orders.data.map((o) => (_jsxs("tr", { "data-testid": `order-${o.id}`, children: [_jsx("td", { children: o.symbol }), _jsx("td", { className: o.side === "buy" ? "pos" : "neg", children: o.side }), _jsx("td", { children: (o.stop_order_type ?? o.order_type).replace(/_/g, " ") }), _jsx("td", { className: "num", children: fmt(o.size, 0) }), _jsx("td", { className: "num", children: fmt(o.unfilled_size, 0) }), _jsx("td", { className: "num", children: price(o.limit_price, tick(o.symbol)) }), _jsx("td", { className: "num", children: price(o.stop_price, tick(o.symbol)) }), _jsx("td", { className: "small", children: [o.reduce_only && "reduce-only", o.post_only && "post-only", o.time_in_force].filter(Boolean).join(" · ") }), _jsx("td", { children: _jsx(Origin, { origin: o.origin }) }), _jsx("td", { className: "small", children: time(o.created_at) }), _jsxs("td", { className: "nowrap", children: [_jsx("button", { className: "small", onClick: () => setEdit(o), children: "Modify" }), _jsx("button", { className: "small danger", onClick: () => void cancel(o), disabled: a.busy, children: "Cancel" })] })] }, o.id))) })] }), _jsx("p", { className: "muted small", children: "Take-profit / stop-loss legs of a bracket are stop orders here: modify their trigger price." })] })) : (_jsx(Empty, { children: "No open orders." })), edit && _jsx(ModifyDialog, { order: edit, onClose: () => setEdit(null) }), cancelAll && _jsx(CancelAllDialog, { symbols: [...new Set(orders.data?.map((o) => o.symbol))], onClose: () => setCancelAll(false) })] }));
}
function ModifyDialog({ order, onClose }) {
    const [size, setSize] = useState(String(order.size ?? ""));
    const [limit, setLimit] = useState(order.limit_price === null ? "" : String(order.limit_price));
    const [stop, setStop] = useState(order.stop_price === null ? "" : String(order.stop_price));
    const a = useAction();
    const body = { symbol: order.symbol };
    if (size.trim() && size.trim() !== String(order.size))
        body.size = Number(size);
    if (limit.trim() && limit.trim() !== String(order.limit_price))
        body.limit_price = limit.trim();
    if (stop.trim() && stop.trim() !== String(order.stop_price))
        body.stop_price = stop.trim();
    const changed = Object.keys(body).length > 1;
    const go = () => a.run(async () => {
        report(`Modify #${order.id}`, await patch(`/orders/${order.id}?wait_s=8`, body));
        onClose();
    });
    return (_jsxs(Modal, { title: `Modify order #${order.id}`, onClose: onClose, children: [_jsxs("p", { className: "muted", children: [order.side, " ", order.symbol, " \u00B7 ", order.order_type.replace(/_/g, " ")] }), _jsxs("label", { children: ["Total size (contracts)", _jsx("input", { inputMode: "numeric", value: size, onChange: (e) => setSize(e.target.value) })] }), order.limit_price !== null && (_jsxs("label", { children: ["Limit price", _jsx("input", { inputMode: "decimal", value: limit, onChange: (e) => setLimit(e.target.value) })] })), order.stop_price !== null && (_jsxs("label", { children: ["Trigger price (TP / SL)", _jsx("input", { inputMode: "decimal", value: stop, onChange: (e) => setStop(e.target.value) })] })), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", disabled: !changed || a.busy, onClick: () => void go(), children: "Modify" }), _jsx("button", { onClick: onClose, children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }));
}
function CancelAllDialog({ symbols, onClose }) {
    const [symbol, setSymbol] = useState("");
    const a = useAction();
    const go = () => a.run(async () => {
        report("Cancel all", await del(`/orders?wait_s=10${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`));
        onClose();
    });
    return (_jsxs(Modal, { title: "Cancel all open orders?", danger: true, onClose: onClose, children: [_jsxs("label", { children: ["Which", _jsxs("select", { value: symbol, onChange: (e) => setSymbol(e.target.value), children: [_jsx("option", { value: "", children: "every symbol" }), symbols.map((s) => (_jsx("option", { children: s }, s)))] })] }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", onClick: () => void go(), disabled: a.busy, children: "Cancel orders" }), _jsx("button", { onClick: onClose, children: "Keep them" })] }), _jsx(ErrorText, { error: a.error })] }));
}
