import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { Origin } from "../components/Origin";
import { Inr } from "../components/Inr";
import { RangeBar, rMultiple } from "../components/RangeBar";
import { post, } from "../api";
import { liqDistancePct, protection, unrealizedPnl } from "../calc";
import { Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { duration, fmt, pnlClass, price, signed, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
import { useLive } from "../stream";
export function Positions() {
    const positions = useQuery("/positions", {
        topics: ["positions"],
        pollMs: 15_000,
    });
    const products = useQuery("/market/products");
    const fills = useQuery("/fills?limit=200", { topics: ["fills"] });
    const orders = useQuery("/orders/open", {
        topics: ["orders"],
        pollMs: 15_000,
    });
    const marks = useLive((s) => s.marks);
    const [close, setClose] = useState(null);
    const prod = (s) => products.data?.find((p) => p.symbol === s);
    const origin = (s) => fills.data?.find((f) => f.symbol === s)?.origin ?? "—";
    return (_jsxs(Card, { title: "Positions", actions: positions.data?.length ? (_jsx("button", { className: "danger", onClick: () => setClose("all"), children: "Close all" })) : undefined, children: [_jsx(ErrorText, { error: positions.error }), positions.data?.length ? (_jsxs("div", { className: "scroll", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Entry" }), _jsx("th", { className: "num", children: "Mark" }), _jsx("th", { className: "num", children: "SL" }), _jsx("th", { className: "num", children: "TP" }), _jsx("th", { children: "SL \u2192 TP" }), _jsx("th", { className: "num", children: "Liq." }), _jsx("th", { className: "num", children: "To liq." }), _jsx("th", { className: "num", children: "Margin" }), _jsx("th", { className: "num", children: "uPnL" }), _jsx("th", { children: "Origin*" }), _jsx("th", { children: "Close" })] }) }), _jsx("tbody", { children: positions.data.map((x) => {
                                    const pr = prod(x.symbol);
                                    const m = marks[x.symbol]?.price ?? x.mark_price;
                                    const u = unrealizedPnl(x.size, x.entry_price, m, pr) ??
                                        x.unrealized_pnl;
                                    const dist = liqDistancePct(m, x.liquidation_price);
                                    const size = Number(x.size) || 0;
                                    const prot = protection(x.symbol, size, orders.data ?? [], Number(m) || null);
                                    const r = rMultiple(size > 0 ? 1 : -1, Number(x.entry_price), prot.sl, Number(m));
                                    const away = (p) => {
                                        const mk = Number(m);
                                        return p !== null && mk
                                            ? ` (${((Math.abs(p - mk) / mk) * 100).toFixed(2)}%)`
                                            : "";
                                    };
                                    return (_jsxs("tr", { "data-testid": `pos-${x.symbol}`, children: [_jsx("td", { children: _jsx(Link, { to: `/trade/${encodeURIComponent(x.symbol)}`, children: x.symbol }) }), _jsx("td", { "data-testid": `side-${x.symbol}`, children: _jsx("span", { className: `side-pill ${size > 0 ? "long" : "short"}`, children: size > 0 ? "LONG · buy" : "SHORT · sell" }) }), _jsx("td", { className: `num ${pnlClass(x.size)}`, children: signed(x.size, 0) }), _jsx("td", { className: "num", children: price(x.entry_price, pr?.tick_size) }), _jsx("td", { className: "num", children: price(m, pr?.tick_size) }), _jsx("td", { className: "num", "data-testid": `sl-${x.symbol}`, children: prot.sl !== null ? (_jsxs("span", { className: "neg", children: [price(prot.sl, pr?.tick_size), _jsx("span", { className: "muted small", children: away(prot.sl) })] })) : (_jsx("span", { className: "warn", title: "No stop-loss order protects this position", children: "none" })) }), _jsx("td", { className: "num", "data-testid": `tp-${x.symbol}`, children: prot.tp !== null ? (_jsxs("span", { className: "pos", children: [price(prot.tp, pr?.tick_size), _jsx("span", { className: "muted small", children: away(prot.tp) })] })) : (_jsx("span", { className: "muted", children: "\u2014" })) }), _jsx("td", { className: "pos-range", "data-testid": `range-${x.symbol}`, children: prot.sl !== null && prot.tp !== null ? (_jsx(RangeBar, { dir: size > 0 ? 1 : -1, entry: Number(x.entry_price), sl: prot.sl, tp: prot.tp, price: Number(m) || null, fmt: (v) => price(v, pr?.tick_size) })) : (_jsx("span", { className: "muted small", children: "needs SL and TP" })) }), _jsx("td", { className: "num", children: price(x.liquidation_price, pr?.tick_size) }), _jsx("td", { className: `num ${dist !== null && dist < 5 ? "neg" : ""}`, children: dist === null ? "—" : `${dist.toFixed(1)}%` }), _jsx("td", { className: "num", children: fmt(x.margin) }), _jsxs("td", { className: `num ${pnlClass(u)}`, children: [signed(u), _jsx(Inr, { usd: u, signed: true }), r !== null && (_jsxs("span", { className: "small", "data-testid": `r-${x.symbol}`, children: [" ", "(", r >= 0 ? "+" : "−", Math.abs(r).toFixed(2), "R)"] }))] }), _jsx("td", { children: _jsx(Origin, { origin: origin(x.symbol) }) }), _jsx("td", { className: "nowrap", children: [25, 50, 75, 100].map((p) => (_jsxs("button", { className: "small", onClick: () => setClose({ symbol: x.symbol, percent: p }), children: [p, "%"] }, p))) })] }, x.symbol));
                                }) })] }), _jsx("p", { className: "muted small", children: "Mark and uPnL update live. SL / TP: the nearest stop-loss and take-profit orders protecting the position (bracket legs or reduce-only exits), with their distance from the mark. Origin* = origin of the latest fill (positions are netted per symbol on Delta)." })] })) : (_jsx(Empty, { children: "No open positions." })), close && _jsx(CloseDialog, { target: close, onClose: () => setClose(null) }), _jsx(RecentlyClosed, {})] }));
}
/** The latest closed positions (round trips) with their result. Gross of fees and funding;
 * the Journal shows the net and the story of each trade. */
function RecentlyClosed() {
    const q = useQuery("/positions/closed", {
        topics: ["fills", "positions"],
    });
    const rows = (q.data ?? []).slice(0, 10);
    const total = rows.reduce((a, r) => a + (Number(r.realized_pnl) || 0), 0);
    return (_jsxs("div", { className: "recently-closed", "data-testid": "recently-closed", children: [_jsxs("h4", { children: ["Recently closed", " ", rows.length > 0 && (_jsxs("span", { className: `small ${pnlClass(total)}`, children: ["(", signed(total), " USD over the last ", rows.length, ")"] }))] }), rows.length === 0 ? (_jsx(Empty, { children: "No closed positions yet." })) : (_jsxs("div", { className: "scroll", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Closed" }), _jsx("th", { children: "Symbol" }), _jsx("th", { children: "Side" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Entry" }), _jsx("th", { className: "num", children: "Exit" }), _jsx("th", { className: "num", children: "PnL (gross)" }), _jsx("th", { className: "num", children: "Held" })] }) }), _jsx("tbody", { children: rows.map((r) => (_jsxs("tr", { children: [_jsx("td", { className: "nowrap", children: time(r.closed_at) }), _jsx("td", { children: r.symbol }), _jsx("td", { children: _jsx("span", { className: `side-pill ${r.side}`, children: r.side.toUpperCase() }) }), _jsx("td", { className: "num", children: fmt(r.size, 0) }), _jsx("td", { className: "num", children: price(r.entry_price) }), _jsx("td", { className: "num", children: price(r.exit_price) }), _jsxs("td", { className: `num ${pnlClass(r.realized_pnl)}`, children: [signed(r.realized_pnl), " USD"] }), _jsx("td", { className: "num", children: duration(r.duration_s) })] }, `${r.symbol}-${r.closed_at}`))) })] }), _jsxs("p", { className: "muted small", children: ["PnL here is before fees and funding.", " ", _jsx(Link, { to: "/journal", children: "Journal" }), " shows the net result and what happened in each trade."] })] }))] }));
}
function CloseDialog({ target, onClose, }) {
    const a = useAction();
    const go = () => a.run(async () => {
        const r = target === "all"
            ? await post("/positions/close-all?wait_s=10")
            : await post(`/positions/${encodeURIComponent(target.symbol)}/close?wait_s=8`, {
                percent: target.percent,
            });
        toast(r.status === "done"
            ? "ok"
            : r.status === "rejected" || r.status === "failed"
                ? "error"
                : "info", `Close ${target === "all" ? "all" : target.symbol}: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}${r.error ? ` (${r.error})` : ""}`);
        onClose();
    });
    return (_jsxs(Modal, { title: "Close position?", danger: true, onClose: onClose, children: [_jsx("p", { children: target === "all"
                    ? "Close ALL positions at market (reduce-only)."
                    : `Close ${target.percent}% of ${target.symbol} at market (reduce-only).` }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", onClick: () => void go(), disabled: a.busy, children: a.busy ? "Closing…" : "Close" }), _jsx("button", { onClick: onClose, children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }));
}
