import { jsx as _jsx, Fragment as _Fragment, jsxs as _jsxs } from "react/jsx-runtime";
import { useEffect, useState } from "react";
import { del, post, qs, } from "../api";
import { RupeeSettings } from "../components/RupeeSettings";
import { SoundSettings } from "../components/SoundSettings";
import { Badge, Card, Empty, ErrorText, Modal, Tabs, toast, } from "../components/ui";
import { deviceName, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { currentSubscription, disablePush, enablePush, isStandalone, pushSupported, } from "../push";
import { navigate } from "../router";
import { live } from "../stream";
import { passkeyRegister, passkeysSupported } from "../webauthn";
import { Deployments } from "./Deployments";
import { Webhooks } from "./Webhooks";
const TABS = [
    ["account", "Account & passkeys"],
    ["devices", "Devices & sessions"],
    ["alerts", "Alerts"],
    ["webhooks", "TradingView webhooks"],
    ["deploy", "Deployments"],
];
export function Settings({ tab, cfg, onSignedOut, }) {
    const current = TABS.find(([t]) => t === tab)?.[0] ?? "account";
    return (_jsxs(_Fragment, { children: [_jsx(Tabs, { tabs: TABS, value: current, onChange: (t) => navigate(`/settings/${t}`) }), current === "account" && _jsx(Account, { onSignedOut: onSignedOut }), current === "devices" && _jsx(Devices, { onSignedOut: onSignedOut }), current === "alerts" && _jsx(Alerts, { cfg: cfg }), current === "webhooks" && _jsx(Webhooks, {}), current === "deploy" && _jsx(Deployments, {})] }));
}
function Account({ onSignedOut }) {
    const me = useQuery("/auth/me");
    const keys = useQuery("/auth/passkeys");
    const [name, setName] = useState("");
    const [removing, setRemoving] = useState(null);
    const a = useAction();
    const add = () => a.run(async () => {
        await passkeyRegister(name.trim() || deviceName(navigator.userAgent));
        toast("ok", "Passkey added");
        setName("");
        keys.reload();
        me.reload();
    });
    const remove = (k) => a.run(async () => {
        await del(`/auth/passkeys/${encodeURIComponent(k.credential_id)}`);
        toast("ok", `Passkey "${k.name ?? "passkey"}" removed`);
        setRemoving(null);
        keys.reload();
    });
    const logout = () => a.run(async () => {
        await post("/auth/logout");
        live.stop();
        onSignedOut();
    });
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Account", children: [_jsx(ErrorText, { error: me.error }), me.data && (_jsxs("dl", { children: [_jsx("dt", { children: "User" }), _jsx("dd", { children: me.data.user }), _jsx("dt", { children: "Signed in with" }), _jsx("dd", { children: me.data.method }), _jsx("dt", { children: "Session started" }), _jsx("dd", { children: time(me.data.created_at) }), _jsx("dt", { children: "Recently confirmed" }), _jsx("dd", { children: me.data.stepped_up
                                    ? "yes (sensitive actions allowed for a few minutes)"
                                    : "no" })] })), _jsx("button", { onClick: () => void logout(), disabled: a.busy, children: "Sign out" })] }), _jsxs(Card, { title: "Passkeys", children: [_jsx("p", { className: "muted", children: "A passkey signs you in and unlocks the app with Face ID, Touch ID, fingerprint or your device PIN. Adding or removing one asks you to confirm it's you." }), keys.data?.length ? (_jsx("ul", { className: "list", children: keys.data.map((k) => (_jsxs("li", { children: [_jsx("b", { children: k.name ?? "passkey" }), " ", _jsxs("span", { className: "muted small", children: ["added ", time(k.created_at), " \u00B7 last used ", time(k.last_used_at)] }), " ", _jsx("button", { className: "small danger", onClick: () => setRemoving(k), children: "Remove" })] }, k.credential_id))) })) : (_jsx(Empty, { children: "No passkeys yet." })), passkeysSupported() ? (_jsxs("div", { className: "row", children: [_jsx("input", { "aria-label": "Passkey name", placeholder: deviceName(navigator.userAgent), value: name, onChange: (e) => setName(e.target.value) }), _jsx("button", { className: "primary", onClick: () => void add(), disabled: a.busy, children: "Add a passkey on this device" })] })) : (_jsx("p", { className: "muted", children: "This browser does not support passkeys." })), _jsx(ErrorText, { error: a.error ?? keys.error })] }), removing && (_jsxs(Modal, { title: "Remove passkey?", danger: true, onClose: () => setRemoving(null), children: [_jsxs("p", { children: ["\u201C", removing.name ?? "passkey", "\u201D will no longer sign in. Your authenticator app code still works."] }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", onClick: () => void remove(removing), disabled: a.busy, children: "Remove" }), _jsx("button", { onClick: () => setRemoving(null), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] })), _jsx(RupeeSettings, {})] }));
}
function Devices({ onSignedOut }) {
    const devices = useQuery("/auth/devices");
    const sessions = useQuery("/auth/sessions");
    const a = useAction();
    const after = (r) => {
        if (r.current) {
            live.stop();
            onSignedOut();
        }
        else {
            devices.reload();
            sessions.reload();
        }
    };
    const revokeDevice = (d) => a.run(async () => {
        if (d.current &&
            !window.confirm("This is the device you are using: you will be signed out and it cannot sign in again until re-enabled from the server shell. Continue?"))
            return;
        after(await del(`/auth/devices/${d.id}`));
        toast("ok", "Device revoked");
    });
    const revokeSession = (s) => a.run(async () => {
        after(await del(`/auth/sessions/${s.id}`));
        toast("ok", "Session ended");
    });
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Devices", children: [_jsxs("p", { className: "muted", children: ["Revoking a device ends its sessions and blocks it from signing in (re-enable from the server shell: ", _jsx("code", { children: "admin enable-device ID" }), "). A sign-in from a new device sends a critical alert."] }), _jsx(ErrorText, { error: devices.error ?? a.error }), devices.data?.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "ID" }), _jsx("th", { children: "Device" }), _jsx("th", { children: "Last seen" }), _jsx("th", { children: "Last IP" }), _jsx("th", { children: "First seen" }), _jsx("th", { children: "Sessions" }), _jsx("th", {})] }) }), _jsx("tbody", { children: devices.data.map((d) => (_jsxs("tr", { "data-testid": `device-${d.id}`, children: [_jsx("td", { children: d.id }), _jsxs("td", { title: d.user_agent ?? "", children: [deviceName(d.user_agent), " ", d.current && _jsx(Badge, { kind: "ok", children: "this device" }), d.revoked && _jsx(Badge, { kind: "critical", children: "revoked" })] }), _jsx("td", { className: "small", children: time(d.last_seen) }), _jsx("td", { className: "small", children: d.last_ip }), _jsx("td", { className: "small", children: time(d.first_seen) }), _jsx("td", { children: d.active_sessions }), _jsx("td", { children: !d.revoked && (_jsx("button", { className: "small danger", onClick: () => void revokeDevice(d), disabled: a.busy, children: "Revoke" })) })] }, d.id))) })] }) })) : (_jsx(Empty, { children: "No devices." }))] }), _jsxs(Card, { title: "Sessions", children: [_jsx(ErrorText, { error: sessions.error }), sessions.data?.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Device" }), _jsx("th", { children: "Method" }), _jsx("th", { children: "Started" }), _jsx("th", { children: "Last active" }), _jsx("th", { children: "IP" }), _jsx("th", {})] }) }), _jsx("tbody", { children: sessions.data.map((s) => (_jsxs("tr", { children: [_jsxs("td", { children: [deviceName(s.user_agent), " ", s.current && _jsx(Badge, { kind: "ok", children: "this session" }), !s.active && _jsx(Badge, { kind: "info", children: "idle" })] }), _jsx("td", { children: s.auth_method }), _jsx("td", { className: "small", children: time(s.created_at) }), _jsx("td", { className: "small", children: time(s.last_seen) }), _jsx("td", { className: "small", children: s.ip }), _jsx("td", { children: _jsx("button", { className: "small danger", onClick: () => void revokeSession(s), disabled: a.busy, children: "End" }) })] }, s.id))) })] }) })) : (_jsx(Empty, { children: "No sessions." }))] })] }));
}
const ROUTING = [
    ["info", "Mattermost", "fills"],
    [
        "important",
        "+ Web Push + ntfy (high)",
        "position opened/closed, risk reject, order failed, agent recovered",
    ],
    [
        "critical",
        "+ ntfy urgent",
        "kill switch, liquidation risk, reconciliation mismatch, agent down, new-device login",
    ],
];
function Alerts({ cfg }) {
    const [severity, setSeverity] = useState("");
    const history = useQuery(`/alerts${qs({ severity, limit: 300 })}`, { topics: ["alerts"] });
    const [subscribed, setSubscribed] = useState(null);
    const [testSev, setTestSev] = useState("important");
    const a = useAction();
    useEffect(() => {
        currentSubscription()
            .then((s) => setSubscribed(!!s))
            .catch(() => setSubscribed(false));
    }, []);
    const toggle = () => a.run(async () => {
        const msg = subscribed ? await disablePush() : await enablePush();
        toast("info", msg);
        setSubscribed(!!(await currentSubscription()));
    });
    const test = () => a.run(async () => {
        await post("/push/test", { severity: testSev });
        toast("ok", `Test ${testSev} alert queued`);
    });
    const ios = /iPhone|iPad/.test(navigator.userAgent);
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Alerts on this device", children: [!cfg.web_push && (_jsx("p", { className: "warn", children: "Web Push is not configured on the server (VAPID keys missing in .env)." })), pushSupported() ? (_jsxs("p", { children: ["Web Push here:", " ", _jsx("b", { "data-testid": "push-state", children: subscribed === null ? "…" : subscribed ? "on" : "off" }), " ", _jsx("button", { onClick: () => void toggle(), disabled: a.busy || !cfg.web_push, children: subscribed ? "Turn off" : "Turn on" })] })) : (_jsxs("p", { className: "warn", children: ["Web Push is not available in this browser", ios && !isStandalone()
                                ? ": on iPhone/iPad (iOS 16.4+) add this app to the Home Screen (Share → Add to Home Screen) and open it from there."
                                : "."] })), _jsx("p", { className: "muted small", children: "Lock-screen notifications show a summary only; details are in the history below." }), _jsxs("div", { className: "row", children: [_jsxs("select", { "aria-label": "Test severity", value: testSev, onChange: (e) => setTestSev(e.target.value), children: [_jsx("option", { children: "info" }), _jsx("option", { children: "important" }), _jsx("option", { children: "critical" })] }), _jsx("button", { onClick: () => void test(), disabled: a.busy, children: "Send test alert" })] }), _jsx(ErrorText, { error: a.error })] }), _jsx(SoundSettings, {}), _jsxs(Card, { title: "Routing (server settings)", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Severity" }), _jsx("th", { children: "Channels" }), _jsx("th", { children: "Examples" })] }) }), _jsx("tbody", { children: ROUTING.map(([s, ch, ex]) => (_jsxs("tr", { children: [_jsx("td", { children: _jsx(Badge, { kind: s, children: s }) }), _jsx("td", { children: ch }), _jsx("td", { className: "small", children: ex })] }, s))) })] }), _jsx("p", { className: "muted small", children: "Channels are configured in the server's .env (MATTERMOST_WEBHOOK_URL, NTFY_TOPIC, VAPID keys, HEALTHCHECKS_URL). Each device chooses Web Push above." })] }), _jsxs(Card, { title: "Alert history", children: [_jsxs("select", { "aria-label": "Severity filter", value: severity, onChange: (e) => setSeverity(e.target.value), children: [_jsx("option", { value: "", children: "all severities" }), _jsx("option", { children: "info" }), _jsx("option", { children: "important" }), _jsx("option", { children: "critical" })] }), _jsx(ErrorText, { error: history.error }), history.data?.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "Severity" }), _jsx("th", { children: "Alert" }), _jsx("th", { children: "Delivery" })] }) }), _jsx("tbody", { children: history.data.map((r) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(r.ts) }), _jsx("td", { children: _jsx(Badge, { kind: r.severity, children: r.severity }) }), _jsxs("td", { children: [_jsx("b", { children: r.title }), r.body && (_jsx("div", { className: "small muted pre", children: r.body }))] }), _jsx("td", { className: "small", children: Object.entries(r.channels ?? {}).map(([ch, res]) => (_jsxs("div", { children: [ch, ":", " ", _jsx("span", { className: String(res).startsWith("sent")
                                                                ? "pos"
                                                                : String(res).startsWith("skipped")
                                                                    ? "muted"
                                                                    : "neg", children: String(res) })] }, ch))) })] }, r.id))) })] }) })) : (_jsx(Empty, { children: "No alerts." }))] })] }));
}
