import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
// The kill switch: cancel all orders, close all positions, block new orders. Activating it
// never needs a step-up (PLAN.md section 8); releasing it does (the API asks).
import { useState } from "react";
import { post } from "../api";
import { useAction } from "../hooks";
import { live, useLive } from "../stream";
import { ErrorText, Modal, toast } from "./ui";
export function KillSwitch({ big }) {
    const kill = useLive((s) => s.kill);
    const [confirm, setConfirm] = useState(null);
    const [reason, setReason] = useState("");
    const a = useAction();
    const activate = () => a.run(async () => {
        await post("/kill-switch", { active: true, reason: reason.trim() || "kill switch from the app" });
        live.setKill({ active: true, reason: reason.trim() || "kill switch from the app" });
        toast("warn", "Kill switch ON: cancelling orders and closing positions");
        setConfirm(null);
    });
    const release = () => a.run(async () => {
        await post("/kill-switch", { active: false, reason: reason.trim() || "released from the app" });
        live.setKill({ active: false, reason: null });
        toast("ok", "Kill switch released: new orders allowed again");
        setConfirm(null);
    });
    const active = kill?.active === true;
    return (_jsxs(_Fragment, { children: [active ? (_jsx("button", { className: `kill released-btn${big ? " big" : ""}`, onClick: () => setConfirm("off"), children: "Kill switch is ON \u00B7 release\u2026" })) : (_jsx("button", { className: `kill${big ? " big" : ""}`, onClick: () => setConfirm("on"), "aria-label": "Kill switch", children: "KILL SWITCH" })), confirm === "on" && (_jsxs(Modal, { title: "Activate the kill switch?", danger: true, onClose: () => setConfirm(null), children: [_jsxs("p", { children: ["Cancels ", _jsx("b", { children: "all" }), " open orders, closes ", _jsx("b", { children: "all" }), " positions at market, and rejects new orders until released."] }), _jsxs("label", { children: ["Reason (optional)", _jsx("input", { value: reason, onChange: (e) => setReason(e.target.value), maxLength: 200 })] }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "kill", onClick: () => void activate(), disabled: a.busy, children: "Yes, kill everything" }), _jsx("button", { onClick: () => setConfirm(null), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] })), confirm === "off" && (_jsxs(Modal, { title: "Release the kill switch?", onClose: () => setConfirm(null), children: [_jsxs("p", { children: ["Reason it was activated: ", _jsx("b", { children: kill?.reason ?? "—" })] }), _jsx("p", { className: "muted", children: "New orders will be accepted again. You will be asked to confirm it's you." }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", onClick: () => void release(), disabled: a.busy, children: "Release" }), _jsx("button", { onClick: () => setConfirm(null), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }))] }));
}
