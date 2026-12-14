import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { SOUND_LABELS, loadPrefs, play, savePrefs, } from "../sounds";
import { Card } from "./ui";
/** Settings -> Alerts: sounds and vibration for order events, on this device. */
export function SoundSettings() {
    const [prefs, setPrefs] = useState(loadPrefs);
    const change = (p) => {
        const next = { ...prefs, ...p };
        savePrefs(next);
        setPrefs(next);
    };
    const canVibrate = typeof navigator !== "undefined" && "vibrate" in navigator;
    return (_jsxs(Card, { title: "Sounds & vibration (this device)", children: [_jsx("p", { className: "small muted", children: "While TradeArena is open: orders placed, changed, cancelled and filled, positions closed (in profit or at a loss), rejected orders and the kill switch. Also for orders from the bot, Mattermost, TradingView and Delta's own app." }), _jsxs("div", { className: "row", children: [_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: prefs.sound, onChange: (e) => change({ sound: e.target.checked }) }), "Sounds"] }), _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: prefs.vibrate, disabled: !canVibrate, onChange: (e) => change({ vibrate: e.target.checked }) }), "Vibration"] })] }), !canVibrate && (_jsx("p", { className: "small muted", children: "This browser cannot vibrate (iPhones do not allow it); sounds still work." })), _jsx("p", { className: "small muted", children: "Try them (turn the phone's silent mode off):" }), _jsx("div", { className: "row wrap", "data-testid": "sound-tests", children: Object.keys(SOUND_LABELS).map((k) => (_jsx("button", { className: "small", onClick: () => play(k, prefs), children: SOUND_LABELS[k] }, k))) })] }));
}
