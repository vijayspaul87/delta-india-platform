import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useState } from "react";
import { BotCard } from "./Bot";
import { deadmanStatus } from "../deadman";
import { unrealizedPnl } from "../calc";
import { Inr } from "../components/Inr";
import { CriticalNews, EconCalendar } from "../components/MarketNews";
import { Badge, Card, Empty, ErrorText, Tabs } from "../components/ui";
import { ago, fmt, pnlClass, price, signed, time } from "../format";
import { useNow, useQuery } from "../hooks";
import { Link } from "../router";
import { useLive } from "../stream";
const PERIODS = [
    ["day", "Today"],
    ["week", "7 days"],
    ["month", "30 days"],
];
export function Dashboard() {
    const [period, setPeriod] = useState("day");
    const pnl = useQuery(`/pnl?period=${period}`, {
        topics: ["fills", "positions"],
        pollMs: 30_000,
    });
    const positions = useQuery("/positions", {
        topics: ["positions"],
    });
    const products = useQuery("/market/products");
    const alerts = useQuery("/alerts?limit=5", {
        topics: ["alerts"],
    });
    const rejects = useQuery("/intents?status=rejected&limit=5", {
        topics: ["intents"],
    });
    const marks = useLive((s) => s.marks);
    const p = pnl.data;
    const prod = (sym) => products.data?.find((x) => x.symbol === sym);
    const livePnl = (positions.data ?? []).reduce((acc, x) => {
        const m = marks[x.symbol]?.price;
        const v = m
            ? unrealizedPnl(x.size, x.entry_price, m, prod(x.symbol))
            : Number(x.unrealized_pnl ?? 0);
        return acc + (v ?? 0);
    }, 0);
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Equity", actions: _jsx(Tabs, { tabs: PERIODS, value: period, onChange: setPeriod }), children: [_jsx(ErrorText, { error: pnl.error }), _jsxs("div", { className: "stats", children: [_jsx(Stat, { label: `Equity (${p?.asset ?? "USD"})`, value: fmt(p?.equity_now), usd: p?.equity_now }), _jsx(Stat, { label: "Change", value: signed(p?.equity_change), cls: pnlClass(p?.equity_change), usd: p?.equity_change, plus: true }), _jsx(Stat, { label: "Realized (gross)", value: signed(p?.realized_pnl_gross), cls: pnlClass(p?.realized_pnl_gross), usd: p?.realized_pnl_gross, plus: true }), _jsx(Stat, { label: "Unrealized (live)", value: signed(livePnl), cls: pnlClass(livePnl), usd: livePnl, plus: true }), _jsx(Stat, { label: "Round trips", value: p ? `${p.closed_positions} (${p.wins} won)` : "—" })] }), _jsx("p", { className: "muted small", children: p?.note })] }), _jsx(EconCalendar, { limit: 4 }), _jsx(CriticalNews, {}), _jsx(BotCard, {}), _jsx(Card, { title: "Open positions", actions: _jsx(Link, { to: "/positions", children: "All positions \u2192" }), children: positions.data?.length ? (_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Symbol" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Entry" }), _jsx("th", { className: "num", children: "Mark" }), _jsx("th", { className: "num", children: "uPnL" })] }) }), _jsx("tbody", { children: positions.data.map((x) => {
                                const pr = prod(x.symbol);
                                const m = marks[x.symbol]?.price ?? x.mark_price;
                                const u = unrealizedPnl(x.size, x.entry_price, m, pr);
                                return (_jsxs("tr", { children: [_jsx("td", { children: x.symbol }), _jsx("td", { className: `num ${pnlClass(x.size)}`, children: fmt(x.size, 0) }), _jsx("td", { className: "num", children: price(x.entry_price, pr?.tick_size) }), _jsx("td", { className: "num", children: price(m, pr?.tick_size) }), _jsx("td", { className: `num ${pnlClass(u)}`, children: signed(u) })] }, x.symbol));
                            }) })] })) : (_jsx(Empty, { children: "No open positions." })) }), _jsx(AgentHealthCard, {}), _jsx(Card, { title: "Recent alerts", actions: _jsx(Link, { to: "/settings/alerts", children: "History \u2192" }), children: alerts.data?.length ? (_jsx("ul", { className: "list", children: alerts.data.map((a) => (_jsxs("li", { children: [_jsx(Badge, { kind: a.severity, children: a.severity }), " ", a.title, " ", _jsx("span", { className: "muted small", children: time(a.ts) })] }, a.id))) })) : (_jsx(Empty, { children: "No alerts yet." })) }), _jsx(Card, { title: "Recent risk rejections", actions: _jsx(Link, { to: "/history/requests", children: "All requests \u2192" }), children: rejects.data?.length ? (_jsx("ul", { className: "list", children: rejects.data.map((r) => (_jsxs("li", { children: [_jsx("b", { children: r.symbol ?? r.action }), " ", r.action, ":", " ", _jsx("span", { className: "neg", children: r.reject_reason }), " ", _jsx("span", { className: "muted small", children: time(r.created_at) })] }, r.id))) })) : (_jsx(Empty, { children: "None." })) })] }));
}
function Stat({ label, value, cls, usd, plus = false, }) {
    return (_jsxs("div", { className: "stat", children: [_jsx("div", { className: "muted small", children: label }), _jsx("div", { className: `value ${cls ?? ""}`, children: value }), usd !== undefined && _jsx(Inr, { usd: usd, signed: plus })] }));
}
const AGENTS = [
    "market_data",
    "risk",
    "execution",
    "reconciliation",
    "strategy_runner",
    "alerts",
];
export function AgentHealthCard() {
    const health = useLive((s) => s.health);
    const now = useNow(2000);
    const dm = deadmanStatus(health, now / 1000);
    return (_jsx(Card, { title: "Agents", children: _jsx("div", { className: "agents", children: AGENTS.map((name) => {
                const h = health[name];
                const ts = h && typeof h.ts === "number" ? h.ts : null;
                const age = ts ? now / 1000 - ts : null;
                const ok = age !== null && age < 30;
                return (_jsxs("div", { className: `agent ${ok ? "ok" : h ? "stale" : "down"}`, "data-testid": `agent-${name}`, children: [_jsx("div", { className: "name", children: name.replace("_", " ") }), _jsx("div", { className: "small", children: ok ? "running" : h ? `stale · ${ago(ts)}` : "not running" }), name === "execution" && ok && (_jsxs("div", { className: `small ${dm.state === "ok" ? "pos" : "neg"}`, "data-testid": "deadman-detail", children: [dm.label, dm.state === "failing" && (_jsx("div", { className: "muted", children: dm.detail }))] }))] }, name));
            }) }) }));
}
