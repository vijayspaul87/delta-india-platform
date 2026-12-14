import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useMemo, useState } from "react";
import { put } from "../api";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { BacktestPanel } from "../components/BacktestPanel";
import { StrategyForm } from "../components/StrategyForm";
import { cleanSettings, STRATEGY_NAME as INDICATOR, } from "../indicator/bayes";
import { Badge, Card, Empty, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { BASE, navigate } from "../router";
export const STATES = [
    "research",
    "backtested",
    "paper",
    "live_small",
    "live",
];
const TRADING = ["paper", "live_small", "live"];
/** What the strategy runner is doing for a strategy right now. */
function RunLine({ run }) {
    if (!run || run.phase === "flat" || !run.phase)
        return _jsx("div", { className: "small muted", children: "flat (no position)" });
    const side = run.side === 1 ? "long" : "short";
    const text = run.phase === "entry"
        ? `entry order: ${side} ${String(run.size)} ${String(run.symbol)} @ ${String(run.entry_price)}`
        : run.phase === "closing"
            ? `closing ${side} ${String(run.symbol)}`
            : `${side} ${String(run.size)} ${String(run.symbol)} · stop ${Number(run.stop).toFixed(2)}`;
    return (_jsxs("div", { className: "small", "data-testid": "run-line", children: [_jsx(Badge, { kind: run.phase === "open" ? "ok" : "info", children: String(run.phase) }), " ", text] }));
}
/** The runner's log for one strategy: signals, entries, fills, stops, exits, skips. */
function Activity({ name }) {
    const q = useQuery(`/strategies/${encodeURIComponent(name)}/events?limit=50`, {
        topics: ["orders", "positions"],
        pollMs: 30_000,
    });
    if (!q.data?.length)
        return _jsx(Empty, { children: "No activity yet. Start the strategy to let it trade." });
    return (_jsx("div", { className: "scroll", children: _jsxs("table", { "data-testid": `activity-${name}`, children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "What" }), _jsx("th", { children: "Details" })] }) }), _jsx("tbody", { children: q.data.map((e, i) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(e.ts) }), _jsx("td", { children: _jsx(Badge, { kind: e.kind === "error"
                                        ? "critical"
                                        : e.kind === "skip"
                                            ? "info"
                                            : "ok", children: e.kind }) }), _jsx("td", { className: "small", children: Object.entries(e.detail)
                                    .map(([k, v]) => `${k}: ${typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}`)
                                    .join(" · ") })] }, i))) })] }) }));
}
export function Strategies({ name } = {}) {
    const q = useQuery("/strategies");
    const a = useAction();
    // /strategies/<name> opens that strategy's settings (e.g. from the Bot page)
    const [open, setOpen] = useState(name ?? null);
    const selected = q.data?.find((s) => s.name === open);
    const change = (s, body) => a.run(async () => {
        await put(`/strategies/${encodeURIComponent(s.name)}/state`, body);
        toast("ok", `${s.name} updated`);
        q.reload();
    });
    return (_jsxs(_Fragment, { children: [_jsxs(Card, { title: "Strategies", children: [_jsxs("p", { className: "muted", children: [_jsx("b", { children: "Start" }), " lets the strategy runner trade it (state paper, on testnet) with its saved settings: entries, an exchange-side stop, trailing and exits all go through Risk \u2192 Execution. Starting and changing a trading strategy ask you to confirm it's you; ", _jsx("b", { children: "Pause" }), " ", "never does (a held position keeps its stop and is still managed). One strategy per symbol; don't let TradingView alerts trade the same symbol."] }), _jsx(ErrorText, { error: q.error ?? a.error }), q.data?.length ? (_jsx("div", { className: "board", children: STATES.map((st) => (_jsxs("div", { className: "column", children: [_jsx("h4", { children: st.replace("_", " ") }), q.data
                                    ?.filter((s) => s.state === st)
                                    .map((s) => (_jsxs("div", { className: "card mini", "data-testid": `strategy-${s.name}`, children: [_jsx("b", { children: s.name }), " ", !s.has_runner ? (_jsx(Badge, { kind: "info", children: "chart only" })) : s.paused || !TRADING.includes(s.state) ? (_jsx(Badge, { kind: "info", children: "stopped" })) : (_jsx(Badge, { kind: "ok", children: "trading" })), s.has_runner && (_jsx(RunLine, { run: s.run })), s.description && (_jsx("p", { className: "small strategy-desc", children: s.description })), s.name === "vj_bayes_ob" && (_jsx("p", { className: "small", children: _jsx("a", { href: `${BASE}/trade`, onClick: (e) => (e.preventDefault(),
                                                    navigate("/trade")), children: "Open on the chart \u2192" }) })), _jsxs("div", { className: "muted small", children: [time(s.updated_at), " ", s.updated_by ?? ""] }), _jsxs("div", { className: "row", children: [_jsx("select", { "aria-label": `State of ${s.name}`, value: s.state, onChange: (e) => void change(s, { state: e.target.value }), disabled: a.busy, children: STATES.map((x) => (_jsx("option", { children: x }, x))) }), _jsx("button", { className: "small", "aria-expanded": open === s.name, onClick: () => setOpen(open === s.name ? null : s.name), children: open === s.name ? "Hide settings" : "Settings" }), s.has_runner &&
                                                    (s.paused || !TRADING.includes(s.state) ? (_jsx("button", { className: "small primary", disabled: a.busy, onClick: () => void change(s, TRADING.includes(s.state)
                                                            ? { paused: false }
                                                            : { state: "paper", paused: false }), children: "Start" })) : (_jsx("button", { className: "small danger", disabled: a.busy, onClick: () => void change(s, { paused: true }), children: "Pause" })))] })] }, s.name)))] }, st))) })) : (_jsx(Empty, { children: "No strategies registered." }))] }), selected && (_jsx("div", { ref: (el) => {
                    if (el && name === selected.name)
                        el.scrollIntoView({ block: "start" });
                }, children: _jsxs(Card, { title: `Settings · ${selected.name}`, children: [selected.name === INDICATOR ? (_jsx(IndicatorSettings, { params: selected.params, onSaved: () => q.reload() })) : selected.schema ? (_jsx(StrategyForm, { name: selected.name, schema: selected.schema, params: (selected.params ?? {}), trading: ["paper", "live_small", "live"].includes(selected.state), onSaved: () => q.reload() })) : (_jsx("p", { className: "muted", children: "This strategy has no settings form." })), selected.has_runner && (_jsxs(_Fragment, { children: [_jsx("h4", { children: "Activity" }), _jsx(Activity, { name: selected.name })] }))] }) })), _jsx(Card, { title: "Backtests", children: q.data && _jsx(BacktestPanel, { strategies: q.data }) })] }));
}
/** The chart indicator's settings (same panel as on the Charts page). */
function IndicatorSettings({ params, onSaved, }) {
    const saved = useMemo(() => cleanSettings(params), [params]);
    const [edit, setEdit] = useState(null);
    const value = edit && edit.base === saved ? edit.value : saved;
    return (_jsx(IndicatorPanel, { value: value, saved: saved, onChange: (v) => setEdit({ base: saved, value: v }), onSaved: onSaved, alwaysOpen: true }));
}
