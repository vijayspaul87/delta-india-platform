import { jsx as _jsx } from "react/jsx-runtime";
import { inrText, useUsdInr } from "../inr";
/** "≈ ₹5,845" under or next to a dollar amount, when a USD -> INR rate is set. */
export function Inr({ usd, signed = false, }) {
    const r = useUsdInr();
    const t = inrText(usd, r, signed);
    return t ? _jsx("span", { className: "inr", children: t }) : null;
}
