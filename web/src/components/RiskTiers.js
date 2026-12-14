import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { post, put } from "../api";
import { useAction, useQuery } from "../hooks";
import { LABELS } from "../pages/Risk";
import { Badge, Card, ErrorText, toast } from "./ui";
const n0 = (v) => v.toLocaleString("en-US");
/** Risk page: pick the order size you trade (500 to 5,000 contracts); its limits become the
 * risk limits for every future order. Raising limits asks for your code. */
export function RiskTiers({ onApplied }) {
    const q = useQuery("/risk-profiles");
    const [picked, setPicked] = useState(null);
    const [edits, setEdits] = useState({});
    const a = useAction();
    const d = q.data;
    if (!d)
        return _jsx(ErrorText, { error: q.error });
    const sel = picked ?? d.active ?? d.tiers[1].contracts;
    const tier = d.tiers.find((t) => t.contracts === sel);
    const value = (k) => edits[k] ?? String(tier.limits[k] ?? "");
    const changed = Object.keys(edits).filter((k) => edits[k] !== String(tier.limits[k]));
    const applied = d.active === sel && d.matches;
    const typed = () => Object.fromEntries(changed.map((k) => [
        k,
        typeof tier.limits[k] === "number" ? Number(edits[k]) : edits[k],
    ]));
    const save = () => a.run(async () => {
        q.set(await put(`/risk-profiles/${sel}`, { limits: typed() }));
        setEdits({});
        toast("ok", `${n0(sel)}-contract tier saved${d.active === sel ? " and applied" : ""}`);
        if (d.active === sel)
            onApplied();
    });
    const apply = () => a.run(async () => {
        if (changed.length)
            await put(`/risk-profiles/${sel}`, { limits: typed() });
        q.set(await post(`/risk-profiles/${sel}/apply`, {}));
        setEdits({});
        toast("ok", `${n0(sel)}-contract tier applied: future orders use its limits`);
        onApplied();
    });
    return (_jsxs(Card, { title: "Order size tiers", children: [_jsxs("p", { className: "small muted", children: ["Pick the size you trade. Its limits become the risk limits for every future order (open orders are not changed). Moving to a larger tier asks for your code; a smaller one applies at once. Dollar limits are worked out from the size at today's BTC price (\u2248 $", d.usd_per_contract.toFixed(2), " per contract) and are yours to edit."] }), _jsx("div", { className: "tier-picker", role: "radiogroup", "aria-label": "Order size tier", children: d.tiers.map((t) => (_jsxs("button", { type: "button", role: "radio", "aria-checked": t.contracts === sel, className: `${t.contracts === sel ? "on" : ""} ${t.contracts === d.active ? "applied" : ""}`, onClick: () => {
                        setPicked(t.contracts);
                        setEdits({});
                    }, children: [n0(t.contracts), t.contracts === d.active && _jsx("span", { "aria-label": "applied", children: " \u2713" })] }, t.contracts))) }), d.active !== null && !d.matches && (_jsxs("p", { className: "warn small", "data-testid": "tier-drift", children: ["A limit was changed by hand after the ", n0(d.active), "-contract tier was applied. Apply it again to go back to its values."] })), _jsxs("p", { children: [_jsxs("b", { children: [n0(sel), " contracts"] }), " \u2248 $", n0(Math.round(sel * d.usd_per_contract)), " ", "of BTC per order", " ", applied ? (_jsx(Badge, { kind: "ok", children: "applied" })) : d.active === sel ? (_jsx(Badge, { kind: "important", children: "changed by hand" })) : null, tier.edited && _jsx("span", { className: "muted small", children: " \u00B7 edited" })] }), _jsx("div", { className: "tier-fields", children: d.fields.map((k) => (_jsxs("label", { children: [LABELS[k] ?? k, _jsx("input", { "aria-label": LABELS[k] ?? k, value: value(k), onChange: (e) => setEdits({ ...edits, [k]: e.target.value }) })] }, k))) }), _jsxs("div", { className: "row", children: [_jsx("button", { type: "button", className: "primary", disabled: a.busy || (applied && !changed.length), onClick: () => void apply(), children: applied && !changed.length
                            ? `${n0(sel)} contracts applied`
                            : `Apply ${n0(sel)} contracts` }), _jsx("button", { type: "button", disabled: a.busy || !changed.length, onClick: () => void save(), children: "Save values" })] }), _jsx(ErrorText, { error: a.error })] }));
}
