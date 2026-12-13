import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
// Trade journal: every trade from opening to flat, explained, with the owner's notes.
import { useMemo, useState } from "react";
import { put } from "../api";
import { Badge, Card, Empty, ErrorText, toast } from "../components/ui";
import { duration, fmt, num, pnlClass, price, signed, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
export const SOURCE_LABEL = {
    manual: "You",
    tradingview: "TradingView",
    strategy: "Strategy",
    stop_loss: "Stop-loss",
    take_profit: "Take-profit",
    kill_switch: "Kill switch",
    liquidation: "Liquidation",
    adl: "Auto-deleverage",
    external: "Outside app",
};
const label = (s) => (s ? (SOURCE_LABEL[s] ?? s) : "still open");
/** Totals for the trades shown: closed count, win rate, net PnL, average R. */
export function summarize(trades) {
    const closed = trades.filter((t) => t.status === "closed" && num(t.net) !== null);
    const wins = closed.filter((t) => (num(t.net) ?? 0) > 0).length;
    const net = closed.reduce((a, t) => a + (num(t.net) ?? 0), 0);
    const rs = closed
        .map((t) => num(t.r_multiple))
        .filter((r) => r !== null);
    return {
        closed: closed.length,
        open: trades.length - closed.length,
        winRate: closed.length ? (wins / closed.length) * 100 : null,
        net,
        avgR: rs.length ? rs.reduce((a, b) => a + b, 0) / rs.length : null,
    };
}
export function Journal({ cfg }) {
    const [symbol, setSymbol] = useState("");
    const [status, setStatus] = useState("");
    const q = useQuery(`/journal?limit=100${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`, {
        topics: ["fills"],
    });
    const trades = useMemo(() => (q.data ?? []).filter((t) => !status || t.status === status), [q.data, status]);
    const s = summarize(trades);
    return (_jsxs("div", { className: "journal", children: [_jsxs(Card, { title: "Trade journal", actions: _jsxs("div", { className: "row", children: [_jsxs("select", { "aria-label": "Symbol filter", value: symbol, onChange: (e) => setSymbol(e.target.value), children: [_jsx("option", { value: "", children: "all symbols" }), cfg.symbols.map((x) => (_jsx("option", { children: x }, x)))] }), _jsxs("select", { "aria-label": "Status filter", value: status, onChange: (e) => setStatus(e.target.value), children: [_jsx("option", { value: "", children: "open and closed" }), _jsx("option", { value: "closed", children: "closed" }), _jsx("option", { value: "open", children: "open" })] })] }), children: [_jsxs("div", { className: "journal-stats", "data-testid": "journal-stats", children: [_jsx(Stat, { label: "Closed trades", value: String(s.closed) }), _jsx(Stat, { label: "Open", value: String(s.open) }), _jsx(Stat, { label: "Win rate", value: s.winRate === null ? "—" : `${fmt(s.winRate, 0)}%` }), _jsx(Stat, { label: "Net PnL (est.)", value: `${signed(s.net)} USD`, cls: pnlClass(s.net) }), _jsx(Stat, { label: "Average R", value: s.avgR === null
                                    ? "—"
                                    : `${s.avgR >= 0 ? "+" : ""}${fmt(s.avgR, 2)}R` })] }), _jsx("p", { className: "muted small", children: "Each trade runs from the first fill that opens a position to the fill that makes it flat. Fees are estimated from the product's rates; funding is not included." }), _jsx(ErrorText, { error: q.error })] }), q.data && !trades.length && (_jsx(Card, { children: _jsx(Empty, { children: "No trades yet. Once an order fills, it shows up here with what happened." }) })), trades.map((t, i) => (_jsx(TradeCard, { t: t, startOpen: i === 0, onSaved: q.reload }, t.key)))] }));
}
function Stat({ label, value, cls = "", }) {
    return (_jsxs("div", { className: "jstat", children: [_jsx("span", { className: "muted small", children: label }), _jsx("b", { className: cls, children: value })] }));
}
function TradeCard({ t, startOpen, onSaved, }) {
    const [open, setOpen] = useState(startOpen);
    const r = num(t.r_multiple);
    return (_jsxs("section", { className: `card trade-card ${t.side}`, "data-testid": `trade-${t.key}`, children: [_jsxs("button", { type: "button", className: "trade-head", "aria-expanded": open, onClick: () => setOpen((o) => !o), children: [_jsx("span", { className: `side-pill ${t.side}`, children: t.side.toUpperCase() }), _jsxs("span", { className: "th-main", children: [_jsxs("b", { children: [fmt(t.size, 0), " ", t.symbol] }), " ", _jsxs("span", { className: "muted", children: [price(t.entry_price), " \u2192", " ", t.status === "closed" ? price(t.exit_price) : "open"] }), _jsxs("span", { className: "th-flow small", children: [label(t.entry_source), " \u2192 ", label(t.exit_source), " \u00B7", " ", duration(t.duration_s), " \u00B7 ", time(t.opened_at)] })] }), _jsx("span", { className: "th-result", children: t.status === "closed" ? (_jsxs(_Fragment, { children: [_jsxs("b", { className: pnlClass(t.net), children: [signed(t.net), " USD"] }), _jsxs("span", { className: "small muted", children: [num(t.roe_pct) !== null && `${signed(t.roe_pct, 1)}% ROE`, r !== null && ` · ${r >= 0 ? "+" : ""}${fmt(r, 2)}R`] })] })) : (_jsx(Badge, { kind: "info", children: "open" })) }), _jsx("span", { className: "chev", "aria-hidden": "true", children: open ? "▴" : "▾" })] }), open && (_jsxs("div", { className: "trade-body", children: [_jsx("div", { className: "story", "data-testid": "trade-story", children: t.story.map((p) => (_jsx("p", { children: p }, p))) }), t.observations.length > 0 && (_jsxs("div", { className: "obs", children: [_jsx("h4", { children: "Worth a look" }), _jsx("ul", { children: t.observations.map((o) => (_jsx("li", { children: o }, o))) })] })), _jsxs("div", { className: "trade-cols", children: [_jsxs("div", { children: [_jsx("h4", { children: "Timeline" }), _jsx("ol", { className: "timeline", children: t.timeline.map((e, i) => (_jsxs("li", { children: [_jsx("span", { className: "muted small", children: time(e.ts) }), _jsx("span", { children: e.text })] }, i))) })] }), _jsxs("dl", { className: "calc trade-nums", children: [_jsx("dt", { children: "Leverage" }), _jsx("dd", { children: num(t.leverage) !== null ? `${fmt(t.leverage, 0)}x` : "—" }), _jsx("dt", { children: "Margin" }), _jsxs("dd", { children: [fmt(t.margin), " USD"] }), _jsx("dt", { children: "Stop-loss / TP" }), _jsxs("dd", { children: [price(t.stop_loss), " / ", price(t.take_profit)] }), _jsx("dt", { children: "Best / worst price" }), _jsxs("dd", { children: [price(t.best_price), " / ", price(t.worst_price)] }), _jsx("dt", { children: "Gross PnL" }), _jsxs("dd", { className: pnlClass(t.pnl), children: [signed(t.pnl), " USD"] }), _jsx("dt", { children: "Fees (est.)" }), _jsxs("dd", { children: [fmt(t.fees_est, 4), " USD"] })] })] }), _jsx(NoteEditor, { t: t, onSaved: onSaved }), _jsx("p", { className: "small", children: _jsxs(Link, { to: `/trade/${encodeURIComponent(t.symbol)}`, children: ["Open ", t.symbol, " on the chart \u2192"] }) })] }))] }));
}
const QUICK_TAGS = [
    "followed plan",
    "early exit",
    "late entry",
    "fomo",
    "news",
    "revenge",
    "a+ setup",
];
function NoteEditor({ t, onSaved }) {
    const [note, setNote] = useState(t.note?.note ?? "");
    const [tags, setTags] = useState(t.note?.tags ?? []);
    const [rating, setRating] = useState(t.note?.rating ?? null);
    const a = useAction();
    const toggle = (x) => setTags((cur) => cur.includes(x) ? cur.filter((y) => y !== x) : [...cur, x]);
    const save = () => a.run(async () => {
        await put(`/journal/${encodeURIComponent(t.key)}/note`, {
            note,
            tags,
            rating,
        });
        toast("ok", "Journal note saved");
        onSaved();
    });
    return (_jsxs("div", { className: "note-editor", children: [_jsx("h4", { children: "Your notes" }), _jsx("textarea", { "aria-label": "Trade note", rows: 3, placeholder: "Why did you take it? What would you do differently?", value: note, onChange: (e) => setNote(e.target.value) }), _jsx("div", { className: "tag-row", children: [...new Set([...QUICK_TAGS, ...tags])].map((x) => (_jsx("button", { type: "button", className: `tag ${tags.includes(x) ? "on" : ""}`, "aria-pressed": tags.includes(x), onClick: () => toggle(x), children: x }, x))) }), _jsxs("div", { className: "row", children: [_jsx("span", { className: "muted small", children: "Rating" }), _jsx("span", { className: "stars", role: "radiogroup", "aria-label": "Rating", children: [1, 2, 3, 4, 5].map((n) => (_jsx("button", { type: "button", role: "radio", "aria-checked": rating === n, "aria-label": `${n} star${n > 1 ? "s" : ""}`, className: rating !== null && n <= rating ? "on" : "", onClick: () => setRating(rating === n ? null : n), children: "\u2605" }, n))) }), _jsx("span", { className: "spacer" }), _jsx("button", { type: "button", className: "primary", disabled: a.busy, onClick: () => void save(), children: "Save note" })] }), _jsx(ErrorText, { error: a.error })] }));
}
