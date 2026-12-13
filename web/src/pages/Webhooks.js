import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { del, patch, post } from "../api";
import { Badge, Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
/** The alert message to paste into TradingView. Kept on one line per field so it reads well. */
export function messageText(example) {
    return JSON.stringify(example, null, 2);
}
/** What a delivered message asked for, in a few words. */
export function describe(p) {
    if (!p)
        return "";
    if ("text" in p)
        return String(p.text).slice(0, 60);
    if (p.action === "ping")
        return `ping ${String(p.symbol ?? "")} (test)`;
    if (p.action === "long" || p.action === "short")
        return `${p.action} ${String(p.size ?? "")} ${String(p.symbol ?? "")}`;
    const trade = p.action === "buy" || p.action === "sell";
    const bits = [
        p.action,
        trade ? p.size : p.action === "close" && p.percent ? `${String(p.percent)}%` : "",
        p.symbol,
        trade && p.type === "limit" ? `@ ${String(p.price)}` : "",
    ];
    return bits.filter((b) => b !== undefined && b !== null && b !== "").join(" ");
}
async function copy(text, what) {
    try {
        await navigator.clipboard.writeText(text);
        toast("ok", `${what} copied`);
    }
    catch {
        toast("error", "Copy failed: select the text and copy it by hand");
    }
}
function Secret({ hook, onClose }) {
    const msg = messageText(hook.message_example);
    return (_jsxs(Modal, { title: `Webhook "${hook.name}" ready`, onClose: onClose, children: [_jsx("p", { className: "warn", children: "The secret is shown only now. If you lose it, make a new one (New secret)." }), _jsxs("label", { children: ["Webhook URL (TradingView alert \u2192 Notifications \u2192 Webhook URL)", _jsxs("div", { className: "row", children: [_jsx("input", { readOnly: true, value: hook.url, "data-testid": "webhook-url", onFocus: (e) => e.currentTarget.select() }), _jsx("button", { onClick: () => void copy(hook.url, "URL"), children: "Copy" })] })] }), _jsxs("label", { children: ["Message (TradingView alert \u2192 Message)", _jsx("pre", { className: "mono", "data-testid": "webhook-message", children: msg })] }), _jsxs("div", { className: "row", children: [_jsx("button", { onClick: () => void copy(msg, "Message"), children: "Copy message" }), _jsx("button", { className: "primary", onClick: onClose, children: "Done" })] }), _jsxs("p", { className: "muted small", children: [_jsx("code", { children: "size" }), " is in Delta contracts (not TradingView units) and at most ", hook.max_size, ". Keep", " ", _jsx("code", { children: "id" }), ": it stops a repeated alert from making a second order."] })] }));
}
function Deliveries({ hook }) {
    const q = useQuery(`/webhooks/${hook.id}/deliveries?limit=50`, { topics: ["orders"], pollMs: 15_000 });
    return (_jsxs("div", { className: "scroll", children: [_jsx(ErrorText, { error: q.error }), q.data?.length ? (_jsxs("table", { "data-testid": `deliveries-${hook.name}`, children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Time" }), _jsx("th", { children: "Message" }), _jsx("th", { children: "Result" }), _jsx("th", { children: "Order" }), _jsx("th", { children: "IP" })] }) }), _jsx("tbody", { children: q.data.map((d) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(d.received_at) }), _jsx("td", { children: describe(d.payload) }), _jsxs("td", { children: [d.accepted ? _jsx(Badge, { kind: "ok", children: "accepted" }) : _jsx(Badge, { kind: "critical", children: "refused" }), " ", _jsx("span", { className: "small", children: d.reason })] }), _jsxs("td", { className: "small", children: [d.intent_status ?? "", d.reject_reason ? `: ${d.reject_reason}` : ""] }), _jsx("td", { className: "small", children: d.ip })] }, d.id))) })] })) : (_jsx(Empty, { children: "No deliveries yet." }))] }));
}
export function Webhooks() {
    const q = useQuery("/webhooks");
    const products = useQuery("/market/products");
    const [name, setName] = useState("");
    const [symbols, setSymbols] = useState([]);
    const [maxSize, setMaxSize] = useState("1");
    const [maxPos, setMaxPos] = useState("1");
    const [cooldown, setCooldown] = useState("60");
    const [editing, setEditing] = useState(null);
    const [created, setCreated] = useState(null);
    const [open, setOpen] = useState(null);
    const [deleting, setDeleting] = useState(null);
    const a = useAction();
    const streamed = (products.data ?? []).filter((p) => p.streamed);
    const toggleSym = (s) => setSymbols((xs) => (xs.includes(s) ? xs.filter((x) => x !== s) : [...xs, s]));
    const create = () => a.run(async () => {
        const h = await post("/webhooks", {
            name: name.trim(),
            symbols,
            max_size: Number(maxSize),
            max_position: Number(maxPos),
            cooldown_s: Number(cooldown),
        });
        setCreated(h);
        setName("");
        setSymbols([]);
        q.reload();
    });
    const setEnabled = (h, enabled) => a.run(async () => {
        await patch(`/webhooks/${h.id}`, { enabled });
        toast("ok", `Webhook ${h.name} ${enabled ? "enabled" : "disabled"}`);
        q.reload();
    });
    const rotate = (h) => a.run(async () => {
        if (!window.confirm(`Make a new secret for ${h.name}? TradingView alerts with the old one stop working.`))
            return;
        setCreated(await post(`/webhooks/${h.id}/rotate`));
    });
    const remove = (h) => a.run(async () => {
        await del(`/webhooks/${h.id}`);
        toast("ok", `Webhook ${h.name} deleted`);
        setDeleting(null);
        q.reload();
    });
    const data = q.data;
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "TradingView webhooks", children: [_jsxs("p", { className: "muted", children: ["A TradingView alert can place, close or cancel orders here. Each order still goes through the risk checks and the kill switch. A webhook can only trade the symbols you pick, up to its max size per order, and at most", " ", data?.rate_per_min ?? "…", " orders a minute. Only TradingView's servers are accepted (", _jsx("code", { children: data?.allowed_ips ?? "…" }), ")."] }), data && !data.public && (_jsx("p", { className: "warn", "data-testid": "webhook-local-warning", children: "This app runs on a local address, which TradingView cannot reach. Set up the Cloudflare Tunnel first (docs/tradingview-webhooks.md); the URL then uses your domain." })), _jsx(ErrorText, { error: q.error ?? a.error }), data?.webhooks.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Name" }), _jsx("th", { children: "Symbols" }), _jsx("th", { children: "Max size" }), _jsx("th", { children: "Max position" }), _jsx("th", { children: "Cooldown" }), _jsx("th", { children: "Status" }), _jsx("th", { children: "Last used" }), _jsx("th", {})] }) }), _jsx("tbody", { children: data.webhooks.map((h) => (_jsxs("tr", { "data-testid": `webhook-${h.name}`, children: [_jsx("td", { children: h.name }), _jsx("td", { children: h.symbols.join(", ") }), _jsx("td", { children: h.max_size }), _jsx("td", { children: h.max_position ?? h.max_size }), _jsx("td", { children: h.cooldown_s ? `${h.cooldown_s}s` : "off" }), _jsx("td", { children: h.enabled ? _jsx(Badge, { kind: "ok", children: "on" }) : _jsx(Badge, { kind: "critical", children: "off" }) }), _jsx("td", { className: "small", children: h.last_used_at ? time(h.last_used_at) : "never" }), _jsxs("td", { className: "row", children: [_jsx("button", { className: "small", onClick: () => setOpen(open === h.id ? null : h.id), children: open === h.id ? "Hide log" : "Log" }), _jsx("button", { className: "small", onClick: () => void copy(h.url, "URL"), children: "Copy URL" }), h.enabled ? (_jsx("button", { className: "small danger", onClick: () => void setEnabled(h, false), disabled: a.busy, children: "Turn off" })) : (_jsx("button", { className: "small", onClick: () => void setEnabled(h, true), disabled: a.busy, children: "Turn on" })), _jsx("button", { className: "small", onClick: () => setEditing(h), disabled: a.busy, children: "Edit limits" }), _jsx("button", { className: "small", onClick: () => void rotate(h), disabled: a.busy, children: "New secret" }), _jsx("button", { className: "small danger", onClick: () => setDeleting(h), disabled: a.busy, children: "Delete" })] })] }, h.id))) })] }) })) : (_jsx(Empty, { children: "No webhooks yet." })), data?.webhooks
                        .filter((h) => h.id === open)
                        .map((h) => (_jsxs("div", { children: [_jsxs("h4", { children: ["Recent deliveries: ", h.name] }), _jsx(Deliveries, { hook: h })] }, h.id)))] }), _jsxs(Card, { title: "New webhook", children: [_jsx("p", { className: "muted small", children: "Asks you to confirm it's you. Turning a webhook off never does." }), _jsxs("label", { children: ["Name", _jsx("input", { value: name, onChange: (e) => setName(e.target.value), placeholder: "e.g. tv-btc-trend", maxLength: 40, "aria-label": "Webhook name" })] }), _jsxs("fieldset", { children: [_jsx("legend", { children: "Symbols it may trade" }), streamed.map((p) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: symbols.includes(p.symbol), onChange: () => toggleSym(p.symbol) }), " ", p.symbol] }, p.symbol)))] }), _jsxs("label", { children: ["Max size per order (contracts)", _jsx("input", { type: "number", min: 1, step: 1, value: maxSize, onChange: (e) => setMaxSize(e.target.value), "aria-label": "Max size per order" })] }), _jsxs("label", { children: ["Max position (contracts, all its orders together)", _jsx("input", { type: "number", min: 1, step: 1, value: maxPos, onChange: (e) => setMaxPos(e.target.value), "aria-label": "Max position" })] }), _jsxs("label", { children: ["Cooldown between entries (seconds, 0 = off)", _jsx("input", { type: "number", min: 0, step: 10, value: cooldown, onChange: (e) => setCooldown(e.target.value), "aria-label": "Cooldown" })] }), _jsx("p", { className: "muted small", children: "Guards against an alert firing again and again: a buy or sell that would take the position past the max is refused, and so is a second entry within the cooldown. Closes and cancels always go through." }), _jsx("button", { className: "primary", onClick: () => void create(), disabled: a.busy || !name.trim() || !symbols.length || !(Number(maxSize) >= 1) || !(Number(maxPos) >= 1), children: "Create webhook" })] }), created && _jsx(Secret, { hook: created, onClose: () => setCreated(null) }), editing && (_jsx(EditLimits, { hook: editing, onClose: () => setEditing(null), onSaved: () => {
                    setEditing(null);
                    q.reload();
                } })), deleting && (_jsxs(Modal, { title: `Delete webhook ${deleting.name}?`, danger: true, onClose: () => setDeleting(null), children: [_jsx("p", { children: "TradingView alerts using it will be refused. Open orders it placed are not touched." }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", onClick: () => void remove(deleting), disabled: a.busy, children: "Delete" }), _jsx("button", { onClick: () => setDeleting(null), children: "Cancel" })] })] }))] }));
}
function EditLimits({ hook, onClose, onSaved }) {
    const [maxSize, setMaxSize] = useState(String(hook.max_size));
    const [maxPos, setMaxPos] = useState(String(hook.max_position ?? hook.max_size));
    const [cooldown, setCooldown] = useState(String(hook.cooldown_s));
    const a = useAction();
    const save = () => a.run(async () => {
        await patch(`/webhooks/${hook.id}`, {
            max_size: Number(maxSize),
            max_position: Number(maxPos),
            cooldown_s: Number(cooldown),
        });
        toast("ok", `Webhook ${hook.name}: limits saved`);
        onSaved();
    });
    return (_jsxs(Modal, { title: `Limits · ${hook.name}`, onClose: onClose, children: [_jsxs("label", { children: ["Max size per order (contracts)", _jsx("input", { type: "number", min: 1, value: maxSize, onChange: (e) => setMaxSize(e.target.value), "aria-label": "Edit max size" })] }), _jsxs("label", { children: ["Max position (contracts)", _jsx("input", { type: "number", min: 1, value: maxPos, onChange: (e) => setMaxPos(e.target.value), "aria-label": "Edit max position" })] }), _jsxs("label", { children: ["Cooldown between entries (seconds, 0 = off)", _jsx("input", { type: "number", min: 0, value: cooldown, onChange: (e) => setCooldown(e.target.value), "aria-label": "Edit cooldown" })] }), _jsx(ErrorText, { error: a.error }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", onClick: () => void save(), disabled: a.busy, children: "Save" }), _jsx("button", { onClick: onClose, children: "Cancel" })] }), _jsx("p", { className: "muted small", children: "Saving asks you to confirm it's you." })] }));
}
