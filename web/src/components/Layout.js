import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useEffect, useRef, useState } from "react";
import { deadmanStatus } from "../deadman";
import { useNow } from "../hooks";
import { Link, usePath } from "../router";
import { watchTables } from "../stackTables";
import { useLive } from "../stream";
import { THEMES, setTheme, useTheme } from "../theme";
import { ICONS } from "./icons";
import { KillSwitch } from "./KillSwitch";
import { LogoMark, Wordmark } from "./Logo";
import { MindsetTicker } from "./Mindset";
// Shown in the phone bottom bar; the rest sit behind "More".
export const PHONE_NAV = new Set(["/", "/trade", "/positions", "/news"]);
export const NAV = [
    ["/", "Dashboard"],
    ["/trade", "Trade"],
    ["/positions", "Positions"],
    ["/orders", "Orders"],
    ["/history", "History"],
    ["/journal", "Journal"],
    ["/news", "News"],
    ["/bot", "Bot"],
    ["/strategies", "Strategies"],
    ["/risk", "Risk"],
    ["/audit", "Audit"],
    ["/server", "Server"],
    ["/settings", "Settings"],
];
const COLLAPSE_KEY = "ta.nav.collapsed";
function initialCollapsed() {
    try {
        const v = localStorage.getItem(COLLAPSE_KEY);
        if (v !== null)
            return v === "1";
    }
    catch {
        /* storage blocked: fall back to the window width */
    }
    return typeof window !== "undefined" && window.innerWidth < 1400;
}
export function Layout({ env, user, children, }) {
    const path = usePath();
    const connected = useLive((s) => s.connected);
    const kill = useLive((s) => s.kill?.active === true);
    const health = useLive((s) => s.health);
    const now = useNow(5000);
    const dm = deadmanStatus(health, now / 1000);
    const theme = useTheme();
    const [collapsed, setCollapsed] = useState(initialCollapsed);
    const [more, setMore] = useState(false);
    const mainRef = useRef(null);
    useEffect(() => (mainRef.current ? watchTables(mainRef.current) : undefined), []);
    const toggle = () => setCollapsed((c) => {
        try {
            localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1");
        }
        catch {
            /* ignore */
        }
        return !c;
    });
    const section = "/" + (path.split("/")[1] ?? "");
    return (_jsxs("div", { className: `app ${collapsed ? "nav-collapsed" : ""}`, children: [_jsxs("header", { className: "top", children: [_jsxs(Link, { to: "/", className: "brand", "aria-label": "TradeArena", children: [_jsx(LogoMark, { size: 30 }), _jsx(Wordmark, {})] }), _jsx("span", { className: `badge ${env === "testnet" ? "testnet" : "prod"}`, children: env === "testnet" ? (_jsxs(_Fragment, { children: [_jsx("span", { className: "hide-phone", children: "DEMO / " }), "TESTNET"] })) : ("LIVE") }), _jsx("span", { className: `dot ${connected ? "on" : "off"}`, title: connected ? "live" : "reconnecting", "aria-label": connected ? "live" : "offline" }), _jsx("span", { className: "spacer" }), _jsxs(Link, { to: "/", className: `badge deadman ${dm.state}`, title: dm.detail, "data-testid": "deadman", children: [_jsx("span", { className: "dm-long", children: dm.label }), _jsx("span", { className: "dm-short", "aria-hidden": "true", children: dm.state === "ok"
                                    ? "Dead-man ✓"
                                    : dm.state === "off"
                                        ? "Trading off"
                                        : "Dead-man ✗" })] }), _jsx("span", { className: "muted user", children: user }), _jsx("select", { className: "theme-pick", "aria-label": "Theme", value: theme, onChange: (e) => setTheme(e.target.value), children: THEMES.map(([t, label]) => (_jsx("option", { value: t, children: label }, t))) }), _jsx(KillSwitch, {})] }), env !== "testnet" && (_jsx("div", { className: "banner live", role: "status", "data-testid": "live-bar", children: "LIVE \u00B7 REAL MONEY on Delta Exchange India \u00B7 every order is real" })), kill && (_jsx("div", { className: "banner danger", role: "alert", children: "Kill switch is active: only cancels and reduce-only closes are allowed." })), _jsxs("div", { className: "shell", children: [_jsxs("nav", { className: `nav ${more ? "more-open" : ""}`, "aria-label": "Main", children: [NAV.map(([to, label]) => (_jsxs(Link, { to: to, className: `${section === to ? "on" : ""} ${PHONE_NAV.has(to) ? "pm" : ""}`, title: label, onClick: () => setMore(false), children: [ICONS[to], _jsx("span", { className: "label", children: label })] }, to))), _jsxs("button", { type: "button", className: `nav-more ${more ? "on" : ""} ${!PHONE_NAV.has(section) ? "here" : ""}`, "aria-expanded": more, onClick: () => setMore((m) => !m), children: [ICONS.more, _jsx("span", { className: "label", children: "More" })] }), more && (_jsx("select", { className: "nav-theme", "aria-label": "Theme (menu)", value: theme, onChange: (e) => setTheme(e.target.value), children: THEMES.map(([t, label]) => (_jsxs("option", { value: t, children: ["Theme: ", label] }, t))) })), _jsx("button", { type: "button", className: "nav-toggle", onClick: toggle, "aria-label": collapsed ? "Expand menu" : "Collapse menu", title: collapsed ? "Expand menu" : "Collapse menu", children: collapsed ? ICONS.expand : ICONS.collapse })] }), _jsxs("div", { className: "content", children: [_jsx(MindsetTicker, {}), _jsx("main", { ref: mainRef, children: children })] })] })] }));
}
