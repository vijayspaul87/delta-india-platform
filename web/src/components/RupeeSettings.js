import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { put } from "../api";
import { inrText, setUsdInr, useUsdInr } from "../inr";
import { useAction } from "../hooks";
import { Card, ErrorText, toast } from "./ui";
/** Settings -> Account: the USD -> INR rate for "≈ ₹" next to dollar amounts. */
export function RupeeSettings() {
    const rate = useUsdInr();
    const [v, setV] = useState(rate ? String(rate) : "");
    const a = useAction();
    const n = Number(v);
    const valid = v.trim() === "" || (Number.isFinite(n) && n > 0 && n < 1000);
    const save = () => a.run(async () => {
        const usd_inr = v.trim() === "" ? null : v.trim();
        await put("/display/usd-inr", { usd_inr });
        setUsdInr(usd_inr);
        toast("ok", usd_inr ? `Rupees shown at ₹${usd_inr} per $1` : "Rupees hidden");
    });
    return (_jsxs(Card, { title: "Amounts in rupees", children: [_jsxs("p", { className: "small muted", children: ["Everything stays in USD (that is how Delta settles). With a rate here, the app, the daily summary, the weekly report and the bot's messages also show ", _jsx("b", { children: "\u2248 \u20B9" }), " next to dollar amounts. Use the rate Delta shows on its deposit / withdraw screen; leave it empty to hide rupees."] }), _jsxs("div", { className: "row", children: [_jsxs("label", { children: ["\u20B9 per $1", _jsx("input", { inputMode: "decimal", value: v, onChange: (e) => setV(e.target.value), placeholder: "e.g. 85.50", "aria-label": "USD to INR rate" })] }), _jsx("button", { type: "button", className: "primary", disabled: a.busy || !valid, onClick: () => void save(), children: "Save rate" })] }), valid && v.trim() !== "" && (_jsxs("p", { className: "small muted", children: ["Example: $100 ", inrText(100, n)] })), _jsx(ErrorText, { error: a.error })] }));
}
