import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { del, put } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Card, Empty, ErrorText, toast } from "./ui";
/** USD for `points` at `lots` (linear contracts: lots x contract value x points). */
export function usdFor(points, lots, perPointPerLot) {
    return points * lots * perPointPerLot;
}
/** A commission rate (0.0005) as a percent ("0.05 %"). */
export function pct(v) {
    if (v === null || v === "")
        return "—";
    return `${String(Number((Number(v) * 100).toFixed(4)))} %`;
}
/** "1 : 3" from stop / target points, or "" when either is missing. */
export function ratioText(stop, target) {
    const s = Number(stop);
    const t = Number(target);
    return s > 0 && t > 0 ? `1 : ${(t / s).toFixed(2).replace(/\.?0+$/, "")}` : "";
}
/** Risk page: SL / TP in price points per symbol, overriding the stop % and R:R. */
export function BracketPresets() {
    const q = useQuery("/bracket-presets");
    const [form, setForm] = useState({ symbol: "", stop: "", target: "" });
    const a = useAction();
    const save = () => a.run(async () => {
        await put(`/bracket-presets/${encodeURIComponent(form.symbol)}`, {
            stop_points: form.stop,
            target_points: form.target,
        });
        toast("ok", `${form.symbol}: SL ${form.stop} / TP ${form.target} points saved`);
        setForm({ symbol: "", stop: "", target: "" });
        q.reload();
    });
    const remove = (symbol) => a.run(async () => {
        await del(`/bracket-presets/${encodeURIComponent(symbol)}`);
        toast("ok", `${symbol}: preset removed (the stop % and R:R apply again)`);
        q.reload();
    });
    const use = (s) => setForm({ symbol: s.symbol, stop: String(s.stop_points), target: String(s.target_points) });
    const valid = form.symbol && Number(form.stop) > 0 && Number(form.target) > 0;
    return (_jsxs(Card, { title: "Stop-loss / take-profit in points, per symbol", children: [_jsx("p", { className: "muted small", children: "A row replaces the stop % and R:R for that symbol in the order ticket, Mattermost setups and TradingView entries. Delete it to go back to the %. Changes ask you to confirm it's you." }), _jsx(ErrorText, { error: q.error ?? a.error }), q.data?.presets.length ? (_jsxs("table", { "data-testid": "presets", children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Symbol" }), _jsx("th", { className: "num", children: "SL points" }), _jsx("th", { className: "num", children: "TP points" }), _jsx("th", { className: "num", children: "R:R" }), _jsx("th", { className: "num", children: "$ at SL / TP" }), _jsx("th", { children: "Changed" }), _jsx("th", {})] }) }), _jsx("tbody", { children: q.data.presets.map((p) => (_jsxs("tr", { children: [_jsx("td", { children: p.symbol }), _jsx("td", { className: "num", children: fmt(p.stop_points) }), _jsx("td", { className: "num", children: fmt(p.target_points) }), _jsxs("td", { className: "num", children: ["1 : ", fmt(p.reward_risk)] }), _jsx("td", { className: "num", children: p.usd_at_sl != null && p.default_order_size ? (_jsxs(_Fragment, { children: [_jsxs("span", { className: "neg", children: ["-$", fmt(p.usd_at_sl, 2)] }), " / ", _jsxs("span", { className: "pos", children: ["+$", fmt(p.usd_at_tp, 2)] }), _jsxs("div", { className: "muted small", children: ["at ", p.default_order_size, " lots"] })] })) : (_jsx("span", { className: "muted small", children: "set a default size" })) }), _jsx("td", { className: "small", children: time(p.updated_at) }), _jsxs("td", { children: [_jsx("button", { className: "small", onClick: () => setForm({ symbol: p.symbol, stop: String(p.stop_points), target: String(p.target_points) }), children: "Edit" }), " ", _jsx("button", { className: "small danger", onClick: () => void remove(p.symbol), disabled: a.busy, children: "Delete" })] })] }, p.symbol))) })] })) : (_jsx(Empty, { children: "No presets: every symbol uses the stop % and R:R above." })), q.data?.instruments?.length ? (_jsxs("div", { "data-testid": "instruments", children: [_jsx("h4", { children: "What a point is worth" }), _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Symbol" }), _jsx("th", { className: "num", children: "1 lot" }), _jsx("th", { className: "num", children: "$ per point per lot" }), _jsx("th", { className: "num", children: "Lots for $1 / point" }), _jsx("th", { className: "num", children: "At your default size" }), _jsx("th", { className: "num", children: "Fees maker / taker" })] }) }), _jsx("tbody", { children: q.data.instruments.map((i) => (_jsxs("tr", { children: [_jsx("td", { children: i.symbol }), _jsxs("td", { className: "num", children: [Number(i.contract_value), " ", i.unit] }), _jsx("td", { className: "num", children: i.inverse ? "inverse" : `$${String(i.usd_per_point_per_lot)}` }), _jsx("td", { className: "num", children: i.lots_for_usd_per_point ? fmt(i.lots_for_usd_per_point, 0) : "—" }), _jsx("td", { className: "num", children: i.default_order_size ? `${i.default_order_size} lots = $${fmt(i.usd_per_point_at_default, 3)} / point` : "—" }), _jsxs("td", { className: "num small", children: [pct(i.maker), " / ", pct(i.taker)] })] }, i.symbol))) })] }), _jsx("p", { className: "muted small", children: "$ result = lots \u00D7 $ per point per lot \u00D7 points moved." })] })) : null, q.data?.suggestions.length ? (_jsxs("div", { "data-testid": "suggestions", children: [_jsx("h4", { children: "From the data (auto-fill)" }), _jsx("ul", { className: "list small", children: q.data.suggestions.map((s) => (_jsxs("li", { children: [_jsx("b", { children: s.symbol }), " at ", fmt(s.price), ": typical 15m move (ATR) ", fmt(s.atr_15m), " points \u2192 SL", " ", _jsx("b", { children: fmt(s.stop_points) }), " (", fmt(s.stop_pct), " %), TP ", _jsx("b", { children: fmt(s.target_points) }), " (1 : ", fmt(s.reward_risk), ")", " ", _jsx("button", { className: "small", onClick: () => use(s), children: "Use" })] }, s.symbol))) })] })) : null, _jsxs("div", { className: "row", children: [_jsx("input", { "aria-label": "Preset symbol", placeholder: "Symbol (BTCUSD)", value: form.symbol, onChange: (e) => setForm({ ...form, symbol: e.target.value.toUpperCase().trim() }) }), _jsx("input", { "aria-label": "SL points", placeholder: "SL points", inputMode: "decimal", value: form.stop, onChange: (e) => setForm({ ...form, stop: e.target.value }) }), _jsx("input", { "aria-label": "TP points", placeholder: "TP points", inputMode: "decimal", value: form.target, onChange: (e) => setForm({ ...form, target: e.target.value }) }), _jsx("span", { className: "muted", children: ratioText(form.stop, form.target) }), _jsx("button", { className: "primary", disabled: !valid || a.busy, onClick: () => void save(), children: q.data?.presets.some((p) => p.symbol === form.symbol) ? "Save" : "Add" })] })] }));
}
