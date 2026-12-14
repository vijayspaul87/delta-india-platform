import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { put } from "../api";
import { useAction } from "../hooks";
import { ErrorText, toast } from "./ui";
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
/** Settings that differ from what is saved (the form's "Save N changes"). */
export function changedKeys(fields, saved, value) {
    return fields.filter((f) => !same(saved[f.key], value[f.key])).map((f) => f.key);
}
/** A strategy's settings form, built from the schema the server sends (fields, limits,
 * defaults), grouped like the Risk limits page. The server validates again on save. */
export function StrategyForm({ name, schema, params, trading, onSaved, }) {
    const saved = { ...schema.defaults, ...params };
    const [edits, setEdits] = useState(null);
    const baseKey = JSON.stringify(saved);
    const value = edits && edits.base === baseKey ? edits.value : saved;
    const a = useAction();
    const changed = changedKeys(schema.fields, saved, value);
    const set = (k, v) => setEdits({ base: baseKey, value: { ...value, [k]: v } });
    const save = () => a.run(async () => {
        const body = Object.fromEntries(schema.fields.map((f) => [f.key, value[f.key]]));
        await put(`/strategies/${encodeURIComponent(name)}/params`, { params: body });
        toast("ok", `${name}: ${changed.length} setting${changed.length === 1 ? "" : "s"} saved`);
        setEdits(null);
        onSaved();
    });
    const groups = [...new Set(schema.fields.map((f) => f.group))];
    const label = (f, o) => f.labels?.[String(o)] ?? String(o);
    return (_jsxs("div", { className: "strategy-form", "data-testid": `strategy-form-${name}`, children: [_jsx("div", { className: "indicator-fields", children: groups.map((g) => (_jsxs("fieldset", { children: [_jsx("legend", { children: g }), schema.fields
                            .filter((f) => f.group === g)
                            .map((f) => {
                            const v = value[f.key];
                            const mark = changed.includes(f.key) ? " changed" : "";
                            if (f.kind === "bool")
                                return (_jsxs("label", { className: `check${mark}`, children: [_jsx("input", { type: "checkbox", checked: Boolean(v), onChange: (e) => set(f.key, e.target.checked) }), " ", f.label] }, f.key));
                            if (f.kind === "multi") {
                                const list = Array.isArray(v) ? v : [];
                                return (_jsx("div", { className: mark, children: (f.options ?? []).map((o) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: list.includes(String(o)), onChange: (e) => set(f.key, e.target.checked ? [...list, String(o)] : list.filter((x) => x !== String(o))) }), " ", label(f, o)] }, String(o)))) }, f.key));
                            }
                            if (f.kind === "select")
                                return (_jsxs("label", { className: mark.trim(), title: f.help, children: [f.label, _jsx("select", { "aria-label": f.label, value: String(v), onChange: (e) => {
                                                const o = (f.options ?? []).find((x) => String(x) === e.target.value);
                                                set(f.key, o ?? e.target.value);
                                            }, children: (f.options ?? []).map((o) => (_jsx("option", { value: String(o), children: label(f, o) }, String(o)))) }), f.help && _jsx("span", { className: "muted small", children: f.help })] }, f.key));
                            return (_jsxs("label", { className: mark.trim(), children: [f.label, _jsx("input", { type: "number", "aria-label": f.label, min: f.min, max: f.max, step: f.step, value: String(v), onChange: (e) => {
                                            const n = Number(e.target.value);
                                            if (e.target.value !== "" && Number.isFinite(n))
                                                set(f.key, f.kind === "int" ? Math.round(n) : n);
                                        } })] }, f.key));
                        })] }, g))) }), _jsx(ErrorText, { error: a.error }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", disabled: a.busy || changed.length === 0, onClick: () => void save(), children: changed.length ? `Save ${changed.length} change${changed.length === 1 ? "" : "s"}` : "No changes" }), changed.length > 0 && (_jsx("button", { disabled: a.busy, onClick: () => setEdits(null), children: "Undo" })), _jsx("button", { disabled: a.busy, onClick: () => setEdits({ base: baseKey, value: { ...schema.defaults } }), children: "Reset to defaults" })] }), _jsx("p", { className: "muted small", children: trading
                    ? "This strategy trades: saving asks you to confirm it's you."
                    : "Not trading yet: saving needs no code. Once it trades (paper or live), changes ask you to confirm it's you." })] }));
}
