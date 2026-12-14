import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { useCallback, useEffect, useState } from "react";
import { BotPage } from "./pages/Bot";
import { Server } from "./pages/Server";
import { ApiError, get, setAuthLostHandler, } from "./api";
import { Layout } from "./components/Layout";
import { StepUpDialog } from "./components/StepUp";
import { Toasts, toast } from "./components/ui";
import { useIdleLock } from "./lock";
import { Audit } from "./pages/Audit";
import { Dashboard } from "./pages/Dashboard";
import { Journal } from "./pages/Journal";
import { EconCalendar, MarketNews } from "./components/MarketNews";
import { UrgentPopups } from "./components/UrgentPopups";
import { soundsFor } from "./sounds";
import { setUsdInr } from "./inr";
import { History } from "./pages/History";
import { Lock } from "./pages/Lock";
import { Login } from "./pages/Login";
import { Orders } from "./pages/Orders";
import { Positions } from "./pages/Positions";
import { Risk } from "./pages/Risk";
import { Settings } from "./pages/Settings";
import { Strategies } from "./pages/Strategies";
import { Trade } from "./pages/Trade";
import { match, usePath } from "./router";
import { live } from "./stream";
export function App() {
    const [boot, setBoot] = useState({ state: "loading" });
    const load = useCallback(() => Promise.all([
        get("/auth/me"),
        get("/app-config"),
        get("/kill-switch"),
    ])
        .then(([me, cfg, kill]) => {
        live.setKill(kill);
        live.start();
        setUsdInr(cfg.usd_inr);
        setBoot({ state: "in", me, cfg });
    })
        .catch((e) => {
        if (!(e instanceof ApiError && e.status === 401))
            toast("error", `Cannot reach the API: ${e instanceof Error ? e.message : String(e)}`);
        setBoot({ state: "out" });
    }), []);
    useEffect(() => {
        const lost = () => {
            live.stop();
            setBoot({ state: "out" });
        };
        setAuthLostHandler(lost);
        live.onUnauthorized = lost;
        void load();
        return () => setAuthLostHandler(null);
    }, [load]);
    const idleMin = boot.state === "in" ? boot.cfg.session_idle_min : 15;
    const { locked, unlock } = useIdleLock(boot.state === "in", idleMin);
    useEffect(() => {
        if (locked)
            live.stop();
    }, [locked]);
    if (boot.state === "loading")
        return _jsx("div", { className: "center muted", children: "Loading\u2026" });
    if (boot.state === "out")
        return (_jsxs(_Fragment, { children: [_jsx(Login, { onDone: () => void load() }), _jsx(Toasts, {})] }));
    if (locked)
        return (_jsxs(_Fragment, { children: [_jsx(Lock, { user: boot.me.user, onUnlocked: () => {
                        unlock();
                        live.start();
                    }, onSignedOut: () => setBoot({ state: "out" }) }), _jsx(StepUpDialog, {}), _jsx(Toasts, {})] }));
    return (_jsxs(_Fragment, { children: [_jsx(Layout, { env: boot.cfg.env, user: boot.me.user, children: _jsx(Routes, { cfg: boot.cfg, onSignedOut: () => setBoot({ state: "out" }) }) }), _jsx(StepUpDialog, {}), _jsx(UrgentPopups, {}), _jsx(OrderSounds, {}), _jsx(Toasts, {})] }));
}
function Routes({ cfg, onSignedOut, }) {
    const path = usePath();
    let m;
    if (path === "/")
        return _jsx(Dashboard, {});
    if ((m = match("/trade/:symbol?", path)))
        return _jsx(Trade, { cfg: cfg, symbol: m.symbol });
    if (path === "/positions")
        return _jsx(Positions, {});
    if (path === "/orders")
        return _jsx(Orders, {});
    if ((m = match("/history/:tab?", path)))
        return _jsx(History, { tab: m.tab });
    if (match("/journal", path))
        return _jsx(Journal, { cfg: cfg });
    if (path === "/news")
        return (_jsxs(_Fragment, { children: [_jsx(EconCalendar, {}), _jsx(MarketNews, {})] }));
    if (path === "/bot")
        return _jsx(BotPage, {});
    if (path === "/server")
        return _jsx(Server, {});
    // the chart lives on the Trade screen now; old /charts links still work
    if ((m = match("/charts/:symbol?", path)))
        return _jsx(Trade, { cfg: cfg, symbol: m.symbol });
    if ((m = match("/strategies/:name?", path)))
        return _jsx(Strategies, { name: m.name });
    if (path === "/risk")
        return _jsx(Risk, {});
    if (path === "/audit")
        return _jsx(Audit, {});
    if ((m = match("/settings/:tab?", path)))
        return _jsx(Settings, { tab: m.tab, cfg: cfg, onSignedOut: onSignedOut });
    return _jsxs("p", { className: "muted", children: ["Not found: ", path] });
}
/** Sounds and vibration for order events (src/sounds.ts). */
function OrderSounds() {
    useEffect(() => soundsFor((cb) => live.onEvent(cb)), []);
    return null;
}
