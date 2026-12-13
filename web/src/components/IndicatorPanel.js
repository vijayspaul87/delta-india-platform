import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { put } from "../api";
import { DEFAULTS, FIELDS, STRATEGY_NAME } from "../indicator/bayes";
import { useAction } from "../hooks";
import { ErrorText, toast } from "./ui";
/** Settings for the chart indicator. Changes apply to the chart at once; "Save" stores them
 * on the server (strategy "vj_bayes_ob") so every device uses the same values. */
export function IndicatorPanel({ value, saved, onChange, onSaved, alwaysOpen = false, }) {
    const [toggled, setOpen] = useState(false);
    const open = alwaysOpen || toggled;
    const a = useAction();
    const dirty = JSON.stringify(value) !== JSON.stringify(saved);
    const groups = [...new Set(FIELDS.map((f) => f.group))];
    const set = (key, v) => onChange({ ...value, [key]: v });
    const save = () => a.run(async () => {
        await put(`/strategies/${STRATEGY_NAME}/params`, { params: value });
        onSaved(value);
        toast("ok", "Indicator settings saved");
    });
    return (_jsxs("div", { className: "indicator-panel", children: [_jsxs("div", { className: "row", children: [!alwaysOpen && (_jsx("button", { className: "small", onClick: () => setOpen(!open), "aria-expanded": open, children: open ? "Hide settings" : "Indicator settings" })), dirty && (_jsxs(_Fragment, { children: [_jsx("span", { className: "badge warn", "data-testid": "indicator-unsaved", children: "unsaved" }), _jsx("button", { className: "small primary", onClick: () => void save(), disabled: a.busy, children: "Save" }), _jsx("button", { className: "small", onClick: () => onChange(saved), disabled: a.busy, children: "Undo" })] }))] }), _jsx(ErrorText, { error: a.error }), open && (_jsxs("div", { className: "indicator-fields", children: [groups.map((g) => (_jsxs("fieldset", { children: [_jsx("legend", { children: g }), FIELDS.filter((f) => f.group === g).map((f) => {
                                const v = value[f.key];
                                if (f.kind === "bool")
                                    return (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: Boolean(v), onChange: (e) => set(f.key, e.target.checked) }), " ", f.label] }, f.key));
                                if (f.kind === "select")
                                    return (_jsxs("label", { children: [f.label, _jsx("select", { value: String(v), onChange: (e) => set(f.key, e.target.value), children: f.options.map((o) => (_jsx("option", { children: o }, o))) })] }, f.key));
                                return (_jsxs("label", { children: [f.label, _jsx("input", { type: "number", "aria-label": f.label, min: f.min, max: f.max, step: f.step, value: String(v), onChange: (e) => {
                                                const n = Number(e.target.value);
                                                if (e.target.value !== "" && Number.isFinite(n))
                                                    set(f.key, Math.min(f.max, Math.max(f.min, f.kind === "int" ? Math.round(n) : n)));
                                            } })] }, f.key));
                            })] }, g))), _jsx("div", { className: "row", children: _jsx("button", { className: "small", onClick: () => onChange(DEFAULTS), children: "Reset to the script's defaults" }) }), _jsxs("p", { className: "muted small", children: ["Same inputs as the TradingView script. Changing them here only changes this chart; the TradingView alert keeps its own settings. Saved as strategy ", _jsx("code", { children: STRATEGY_NAME }), " (state: research). Once a strategy trades, changing it asks you to confirm it's you."] })] }))] }));
}
