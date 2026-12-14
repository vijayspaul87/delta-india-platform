import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
/** Where the price is between a position's stop-loss (left, red) and take-profit (right,
 * green): white marker = price, grey tick = entry. Used by the bot card and Positions. */
export function rangeProgress(dir, sl, tp, p) {
    const span = (tp - sl) * dir;
    return span ? Math.min(1, Math.max(0, ((p - sl) * dir) / span)) : 0.5;
}
/** Profit in multiples of the risk (entry -> stop distance); null without a stop. */
export function rMultiple(dir, entry, sl, p) {
    if (sl === null || !entry || entry === sl)
        return null;
    return ((p - entry) * dir) / Math.abs(entry - sl);
}
export function RangeBar({ dir, entry, sl, tp, price, fmt, }) {
    return (_jsxs("div", { className: "bot-range", "aria-label": "Price between stop-loss and take-profit", children: [_jsxs("span", { className: "bot-range-bar", children: [price !== null && (_jsx("i", { style: { left: `${rangeProgress(dir, sl, tp, price) * 100}%` } })), _jsx("em", { style: { left: `${rangeProgress(dir, sl, tp, entry) * 100}%` }, title: "entry" })] }), _jsxs("span", { className: "small neg", children: ["SL ", fmt(sl)] }), _jsx("span", { className: "small muted", children: price !== null ? fmt(price) : "—" }), _jsxs("span", { className: "small pos", children: ["TP ", fmt(tp)] })] }));
}
