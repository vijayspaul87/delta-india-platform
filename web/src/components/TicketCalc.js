import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
// Order-ticket helpers that work from the leverage: size by margin or % of available margin,
// live cost / liquidation summary, and TP / SL set by return on margin (ROE).
import { useEffect, useState } from "react";
import { contractsForMargin, contractsForRisk, rewardRisk, roundDownToStep, liquidationPrice, marginFor, notional, outcomeAt, priceForRoe, roundToTick, } from "../calc";
import { fmt, num, price } from "../format";
const PCTS = [10, 25, 50, 75, 100];
export function feeRate(p, postOnly) {
    return (num(postOnly ? p?.maker_commission_rate : p?.taker_commission_rate) ?? 0);
}
/** Size input: contracts, USD margin at the current leverage, or USD risked to the stop;
 * always rounded down to the lot (e.g. multiples of 500). */
export function Sizing({ c, size, onSize, lot, onLot, }) {
    const [mode, setMode] = useState("contracts");
    const [amount, setAmount] = useState("");
    const lev = c.leverage ?? 0;
    const fee = feeRate(c.product, c.postOnly);
    const step = lot > 0 ? lot : 1;
    const fromAmount = (m, md) => {
        if (!(m > 0) || !c.entry)
            return 0;
        if (md === "risk")
            return c.stop ? contractsForRisk(m, c.entry, c.stop, c.product, step) : 0;
        return lev
            ? roundDownToStep(contractsForMargin(m, lev, c.entry, c.product, fee), step)
            : 0;
    };
    const setFromAmount = (v, md = mode) => {
        setAmount(v);
        const n0 = fromAmount(Number(v), md);
        onSize(Number(v) > 0 ? String(n0) : "");
    };
    // risk sizing follows the stop and the entry as they change
    useEffect(() => {
        if (mode !== "risk" || !(Number(amount) > 0))
            return;
        const next = String(fromAmount(Number(amount), "risk"));
        if (next !== size)
            onSize(next);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [mode, amount, c.stop, c.entry, step]);
    const n = Number(size) || 0;
    const unit = c.product?.contract_unit_currency ?? "";
    const cv = num(c.product?.contract_value ?? null);
    const offLot = step > 1 && n > 0 && n % step !== 0;
    const bump = (d) => onSize(String(Math.max(0, roundDownToStep(n, step) + d * step)));
    return (_jsxs("div", { className: "sizing", children: [_jsxs("div", { className: "sizing-head", children: [_jsx("span", { children: "Size" }), _jsx("div", { className: "seg small seg3", role: "radiogroup", "aria-label": "Size in", children: [
                            ["contracts", "Contracts"],
                            ["margin", "Margin $"],
                            ["risk", "Risk $"],
                        ].map(([m, label]) => (_jsx("button", { type: "button", role: "radio", "aria-checked": mode === m, className: mode === m ? "on" : "", onClick: () => {
                                setMode(m);
                                if (m !== "contracts" && amount)
                                    setFromAmount(amount, m);
                            }, children: label }, m))) })] }), mode === "contracts" ? (_jsxs("span", { className: "with-btn", children: [_jsx("button", { type: "button", "aria-label": "One lot less", onClick: () => bump(-1), children: "\u2212" }), _jsx("input", { name: "size", "aria-label": "Size (contracts)", inputMode: "numeric", value: size, onChange: (e) => onSize(e.target.value) }), _jsx("button", { type: "button", "aria-label": "One lot more", onClick: () => bump(1), children: "+" })] })) : (_jsx("input", { name: mode === "risk" ? "risk_usd" : "margin", "aria-label": mode === "risk" ? "Risk (USD)" : "Margin (USD)", inputMode: "decimal", placeholder: mode === "risk"
                    ? "USD you accept to lose at the stop"
                    : "USD of margin to use", value: amount, onChange: (e) => setFromAmount(e.target.value) })), mode !== "risk" && (_jsx("div", { className: "pct-row", role: "group", "aria-label": "Use a share of available margin", children: PCTS.map((p) => (_jsxs("button", { type: "button", disabled: !c.available || !c.entry || !lev, onClick: () => {
                        setMode("margin");
                        setFromAmount(((c.available ?? 0) * p) / 100 + "", "margin");
                    }, children: [p, "%"] }, p))) })), _jsxs("div", { className: "lot-row small", children: [_jsxs("label", { className: "inline", children: ["Lot", _jsx("input", { name: "lot", "aria-label": "Lot size (contracts)", inputMode: "numeric", value: String(step), onChange: (e) => onLot(Math.max(1, Math.floor(Number(e.target.value) || 1))) })] }), _jsx("span", { className: "muted", children: step > 1
                            ? `sizes round down to multiples of ${step}`
                            : "any whole number of contracts" })] }), _jsx("p", { className: `small sizing-note ${offLot ? "warn" : "muted"}`, "data-testid": "size-note", children: mode === "risk" && !c.stop
                    ? "Set a stop-loss below (Bracket) to size from risk."
                    : offLot
                        ? `${fmt(n, 0)} is not a multiple of your lot (${step}).`
                        : `= ${fmt(n, 0)} contracts${step > 1 ? ` (${fmt(n / step, 2)} lots)` : ""}${cv ? ` · ${fmt(n * cv, 4)} ${unit}` : ""} at ${lev || "?"}x` })] }));
}
/** What the order costs and where it would be liquidated, recomputed as you type. */
export function CostSummary({ c, size }) {
    const lev = c.leverage ?? 0;
    const e = c.entry;
    const mm = num(c.product?.maintenance_margin_pct ?? null);
    const tick = c.product?.tick_size;
    const not = e ? notional(size, e, c.product) : null;
    const mar = e ? marginFor(size, lev, e, c.product) : null;
    const fee = not !== null ? not * feeRate(c.product, c.postOnly) : null;
    const liq = e && mm !== null ? liquidationPrice(e, lev, mm, c.long) : null;
    const dist = e && liq ? (Math.abs(e - liq) / e) * 100 : null;
    const short = c.available !== null &&
        mar !== null &&
        fee !== null &&
        mar + fee > c.available;
    return (_jsxs("dl", { className: "calc", "data-testid": "cost-summary", children: [_jsx("dt", { children: "Leverage" }), _jsx("dd", { children: lev ? `${fmt(lev, 0)}x` : "—" }), _jsx("dt", { children: "Notional" }), _jsx("dd", { children: not !== null ? `${fmt(not)} USD` : "—" }), _jsx("dt", { children: "Margin required" }), _jsx("dd", { className: short ? "neg" : "", "data-testid": "margin-req", children: mar !== null ? `${fmt(mar)} USD` : "—" }), _jsx("dt", { children: "Available margin" }), _jsx("dd", { children: c.available !== null ? `${fmt(c.available)} USD` : "—" }), _jsx("dt", { children: "Est. fee" }), _jsx("dd", { children: fee !== null ? `${fmt(fee, 4)} USD` : "—" }), _jsx("dt", { children: "Liq. price \u2248" }), _jsxs("dd", { "data-testid": "liq-est", children: [liq !== null ? price(liq, tick) : "—", dist !== null && (_jsxs("span", { className: "muted small", children: [" (", fmt(dist, 2), "% away)"] }))] }), short && (_jsxs("dd", { className: "neg full", role: "alert", children: ["Not enough available margin for this size at ", fmt(lev, 0), "x."] }))] }));
}
/** One bracket leg: a price, or a return on margin that sets the price. */
export function BracketLeg({ kind, c, size, value, onPrice, }) {
    const [roe, setRoe] = useState("");
    const lev = c.leverage ?? 0;
    const e = c.entry;
    const sign = kind === "tp" ? 1 : -1;
    const px = num(value);
    const out = e && px && lev ? outcomeAt(e, px, size, lev, c.long, c.product) : null;
    const shownRoe = roe !== ""
        ? roe
        : out
            ? fmt(Math.abs(out.roePct), 1).replace(/,/g, "")
            : "";
    const mm = num(c.product?.maintenance_margin_pct ?? null);
    const liq = e && mm !== null && lev ? liquidationPrice(e, lev, mm, c.long) : null;
    const pastLiq = kind === "sl" && px && liq ? (c.long ? px <= liq : px >= liq) : false;
    return (_jsxs("div", { className: "leg", children: [_jsxs("label", { className: "inline", children: [kind === "tp" ? "Take-profit" : "Stop-loss", _jsx("input", { name: kind, inputMode: "decimal", value: value, onChange: (ev) => {
                            setRoe("");
                            onPrice(ev.target.value);
                        } })] }), _jsxs("label", { className: "inline roe", children: [kind === "tp" ? "+" : "−", "ROE %", _jsx("input", { name: `${kind}_roe`, inputMode: "decimal", value: shownRoe, onChange: (ev) => {
                            const v = ev.target.value;
                            setRoe(v);
                            const r = Number(v);
                            if (e && lev && r > 0)
                                onPrice(roundToTick(priceForRoe(e, lev, sign * r, c.long), c.product?.tick_size));
                            else if (v === "")
                                onPrice("");
                        } })] }), _jsx("span", { className: `small leg-out ${out ? (out.pnl >= 0 ? "pos" : "neg") : "muted"}`, "data-testid": `${kind}-outcome`, children: out
                    ? `${out.pnl >= 0 ? "+" : ""}${fmt(out.pnl, 2)} USD (${out.roePct >= 0 ? "+" : ""}${fmt(out.roePct, 1)}%)`
                    : "" }), pastLiq && (_jsxs("span", { className: "warn small full", children: ["This stop is past the liquidation price (\u2248", " ", price(liq, c.product?.tick_size), "): you would be liquidated first."] }))] }));
}
/** Reward:risk of the bracket, before and after round-trip fees, and the auto take-profit. */
export function RewardRiskRow({ c, takeProfit, rr, autoTp, onPrefs, defaultStopPct, onDefaultStop, }) {
    const fee = feeRate(c.product, c.postOnly);
    const v = c.entry && c.stop && takeProfit
        ? rewardRisk(c.entry, c.stop, takeProfit, fee)
        : null;
    // fees taking a quarter or more of the planned edge is worth a warning
    const weak = v !== null && v.net < v.gross * 0.75;
    return (_jsxs("div", { className: "rr-row", children: [defaultStopPct ? (_jsxs("button", { type: "button", className: "small-btn", onClick: onDefaultStop, disabled: !c.entry, children: ["Stop-loss at the default ", defaultStopPct, "% (Risk page)"] })) : null, _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: autoTp, onChange: (e) => onPrefs({ rr, autoTp: e.target.checked }) }), " ", "Take-profit at 1:", _jsx("input", { className: "rr-input", "aria-label": "Reward to risk", inputMode: "decimal", value: String(rr), onChange: (e) => {
                            const x = Number(e.target.value);
                            if (x > 0)
                                onPrefs({ rr: x, autoTp });
                        } }), " ", "from the stop"] }), _jsx("span", { className: `small ${weak ? "warn" : "muted"}`, "data-testid": "rr", children: v
                    ? `R:R 1:${fmt(v.gross, 2)} · after fees 1:${fmt(v.net, 2)}${weak ? " (fees take much of the edge: a wider stop and target, or maker limit orders, keep more)" : ""}`
                    : "Set a stop-loss to see the reward:risk." })] }));
}
