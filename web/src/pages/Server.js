import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { put } from "../api";
import { Badge, Card, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useNow, useQuery } from "../hooks";
import { Link } from "../router";
/** 1536 -> "1.5 KB", 3.2e9 -> "3.0 GB". */
export function bytes(n) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let v = n;
    let i = 0;
    while (v >= 1024 && i < units.length - 1) {
        v /= 1024;
        i += 1;
    }
    return `${i === 0 ? v : v.toFixed(1)} ${units[i]}`;
}
function Meter({ pct, warn, crit, }) {
    const cls = pct >= crit ? "crit" : pct >= warn ? "warn" : "ok";
    return (_jsx("div", { className: `meter ${cls}`, role: "meter", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100, children: _jsx("span", { style: { width: `${Math.min(100, Math.max(0, pct))}%` } }) }));
}
function Renewal({ s, onSaved, }) {
    const [date, setDate] = useState(s.renewal_date ?? "");
    const [provider, setProvider] = useState(s.provider);
    const [notes, setNotes] = useState(s.notes);
    const a = useAction();
    const save = () => a.run(async () => {
        await put("/server/info", {
            renewal_date: date || null,
            provider,
            notes,
        });
        toast("ok", "Server renewal saved");
        onSaved();
    });
    const left = s.days_left;
    return (_jsxs(Card, { title: "Server renewal", children: [_jsx("p", { children: left === null ? (_jsx("span", { className: "muted", children: "No renewal date set: you will not be reminded." })) : (_jsx(Badge, { kind: left <= 7 ? "critical" : left <= 30 ? "important" : "ok", children: left < 0 ? `overdue by ${-left} days` : `${left} days left` })) }), _jsxs("div", { className: "row", children: [_jsxs("label", { children: ["Renews on", _jsx("input", { type: "date", "aria-label": "Renewal date", value: date, onChange: (e) => setDate(e.target.value) })] }), _jsxs("label", { children: ["Provider", _jsx("input", { "aria-label": "Provider", value: provider, onChange: (e) => setProvider(e.target.value), placeholder: "e.g. Hostinger" })] })] }), _jsxs("label", { children: ["Notes", _jsx("input", { "aria-label": "Notes", value: notes, onChange: (e) => setNotes(e.target.value), placeholder: "plan, price, login link\u2026" })] }), _jsx("div", { className: "row", children: _jsx("button", { className: "primary", disabled: a.busy, onClick: () => void save(), children: "Save" }) }), _jsx("p", { className: "small muted", children: "Reminders go to Mattermost and your phone 30, 14, 7, 3 and 1 days before, and on the day." }), _jsx(ErrorText, { error: a.error })] }));
}
export function Server() {
    const q = useQuery("/server/status", { pollMs: 30_000 });
    const s = q.data;
    const nowMs = useNow(5000);
    const now = nowMs / 1000;
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Alarms", children: [_jsx(ErrorText, { error: q.error }), s &&
                        (s.alarms.length ? (_jsx("ul", { className: "list", "data-testid": "server-alarms", children: s.alarms.map((a) => (_jsxs("li", { children: [_jsx(Badge, { kind: a.level === "critical" ? "critical" : "important", children: a.level.toUpperCase() }), " ", a.text] }, a.text))) })) : (_jsx("p", { className: "pos", "data-testid": "server-alarms", children: "\u2713 Nothing alarming: disk, memory, CPU, agents and renewal are fine." })))] }), s && (_jsxs(_Fragment, { children: [_jsx(Card, { title: "Server", children: _jsxs("dl", { className: "server-dl", children: [_jsx("dt", { children: "Disk" }), _jsxs("dd", { children: [_jsx(Meter, { pct: s.disk.used_pct, warn: 80, crit: 85 }), s.disk.used_pct, "% used \u00B7 ", _jsxs("b", { children: [s.disk.free_gb, " GB free"] }), " of", " ", s.disk.total_gb, " GB"] }), _jsx("dt", { children: "Memory" }), _jsxs("dd", { children: [_jsx(Meter, { pct: 100 - s.memory.available_pct, warn: 85, crit: 90 }), s.memory.available_gb, " GB free of ", s.memory.total_gb, " GB (", s.memory.available_pct, "% free)"] }), _jsx("dt", { children: "CPU" }), _jsxs("dd", { children: [_jsx(Meter, { pct: s.load.busy_pct, warn: 80, crit: 150 }), s.load.busy_pct, "% busy (load ", s.load.load1, " / ", s.load.load5, " /", " ", s.load.load15, " on ", s.load.cpus, " cores)"] }), _jsx("dt", { children: "Up for" }), _jsxs("dd", { children: [s.load.uptime_days ?? "—", " days"] }), _jsx("dt", { children: "Version" }), _jsxs("dd", { children: [_jsx("code", { children: s.version.head ?? "—" }), " ", _jsx(Link, { to: "/settings/deploy", children: "Deployments \u2192" })] })] }) }), _jsxs(Card, { title: "Database", children: [_jsxs("p", { children: ["Postgres: ", _jsx("b", { children: bytes(s.database.bytes) }), " \u00B7 Redis:", " ", bytes(s.redis.used_bytes), " (peak ", bytes(s.redis.peak_bytes), ")"] }), _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Largest tables" }), _jsx("th", { className: "num", children: "Size" })] }) }), _jsx("tbody", { children: s.database.tables.map((t) => (_jsxs("tr", { children: [_jsx("td", { children: t.name }), _jsx("td", { className: "num", children: bytes(t.bytes) })] }, t.name))) })] }), _jsx("p", { className: "small muted", children: "Old ticks and order-book snapshots are trimmed automatically; candles are kept (compressed)." })] }), _jsx(Card, { title: "Agents", children: _jsx("ul", { className: "list", children: Object.entries(s.agents).map(([name, h]) => (_jsxs("li", { children: [h ? (_jsx("span", { className: "pos", children: "\u25CF" })) : (_jsx("span", { className: "neg", children: "\u25CF" })), " ", name, " ", _jsx("span", { className: "small muted", children: h
                                            ? `checked ${Math.max(0, Math.round(now - h.ts))}s ago`
                                            : "not reporting" })] }, name))) }) }), _jsx(Renewal, { s: s.server, onSaved: q.reload }, `${s.server.renewal_date}-${s.server.provider}`), _jsx(Card, { title: "Grafana (charts of the server over time)", children: s.grafana.up ? (_jsxs(_Fragment, { children: [_jsx("p", { children: "Grafana is running: dashboards of CPU, memory, disk, the database, Redis and every agent over time." }), _jsx("a", { className: "button primary", href: s.grafana.url, target: "_blank", rel: "noopener noreferrer", children: "Open Grafana \u2197" }), _jsxs("p", { className: "small muted", children: ["Opens in a new tab (", s.grafana.url, ")."] })] })) : (_jsxs(_Fragment, { children: [_jsx("p", { className: "muted", children: "Grafana is not running on the server yet. To turn it on (once):" }), _jsxs("ol", { className: "small wrap-any", children: [_jsxs("li", { children: ["On the server, as tradearena, add to ", _jsx("code", { children: ".env" }), ":", " ", _jsx("code", { children: "GRAFANA_ADMIN_PASSWORD=" }), " + a long password (", _jsx("code", { children: "openssl rand -base64 24" }), ") and", " ", _jsx("code", { children: "GRAFANA_ROOT_URL=https://grafana.tradearena.co.in" }), " ", "and ", _jsx("code", { children: "GRAFANA_COOKIE_SECURE=true" }), "."] }), _jsxs("li", { children: ["Run ", _jsx("code", { children: "bash scripts/server.sh up" }), "."] }), _jsxs("li", { children: ["Cloudflare Zero Trust \u2192 Access \u2192 Applications: add", " ", _jsx("code", { children: "grafana.tradearena.co.in" }), " with your email (the tunnel route already exists)."] })] }), _jsx("p", { className: "small muted", children: "Then this card shows an Open Grafana button. User: admin." })] })) }), _jsxs("p", { className: "small muted", children: ["Updated ", time(new Date(nowMs).toISOString()), " \u00B7 refreshes every 30 s."] })] }))] }));
}
