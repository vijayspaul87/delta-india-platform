import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { ago } from "../format";
import { useNow, useQuery } from "../hooks";
import { Link } from "../router";
import { Badge, Card, Empty, ErrorText, Tabs } from "./ui";
const TOPIC_KIND = { crypto: "info", forex: "", world: "important" };
const TOPICS = [
    ["all", "All"],
    ["crypto", "Crypto"],
    ["forex", "Forex / macro"],
    ["world", "World"],
];
/** Only http(s) links are rendered (feed content is untrusted). */
export function safeLink(url) {
    return /^https?:\/\//i.test(url) ? url : undefined;
}
export function newsPath(filter, majorOnly, criticalOnly = false) {
    const q = new URLSearchParams({ hours: "24", limit: criticalOnly ? "5" : "50" });
    if (filter !== "all")
        q.set("topic", filter);
    if (majorOnly)
        q.set("major_only", "true");
    if (criticalOnly)
        q.set("critical_only", "true");
    return `/news?${q.toString()}`;
}
/** Dashboard box: only the critical headlines of the last 24 h; the rest is on News. */
export function CriticalNews() {
    const q = useQuery(newsPath("all", false, true), { pollMs: 120_000 });
    const now = useNow(60_000);
    return (_jsxs(Card, { title: "Critical news (24 h)", actions: _jsx(Link, { to: "/news", children: "All news \u2192" }), children: [_jsx(ErrorText, { error: q.error }), q.data?.length ? (_jsx("ul", { className: "list news", children: q.data.map((n) => (_jsxs("li", { className: "major", children: [_jsx(Badge, { kind: "critical", children: "CRITICAL" }), " ", _jsx(Badge, { kind: TOPIC_KIND[n.topic], children: n.topic }), " ", _jsx("a", { href: safeLink(n.link), target: "_blank", rel: "noopener noreferrer", children: n.title }), _jsxs("div", { className: "muted small", children: [n.source, " \u00B7 ", ago(n.published_at, now)] })] }, n.id))) })) : (_jsx(Empty, { children: q.loading ? "Loading…" : "Nothing critical in the last 24 hours." }))] }));
}
/** "in 2h 05m" / "in 4m" / "released 12m ago". */
export function countdown(at, now) {
    const m = Math.round((Date.parse(at) - now) / 60_000);
    if (m < 0)
        return `released ${-m}m ago`;
    if (m === 0)
        return "now";
    const d = Math.floor(m / 1440);
    const h = Math.floor((m % 1440) / 60);
    if (d)
        return `in ${d}d ${h}h`;
    return h ? `in ${h}h ${String(m % 60).padStart(2, "0")}m` : `in ${m}m`;
}
function ist(at) {
    return new Date(Date.parse(at) + 330 * 60_000).toISOString().slice(5, 16).replace("T", " ") + " IST";
}
/** US macro releases (CPI, FOMC, NFP ...): alerts and pop-ups 30 min / 5 min before and at release. */
export function EconCalendar({ limit = 20 }) {
    const q = useQuery("/news/calendar?days=7", { pollMs: 300_000 });
    const now = useNow(30_000);
    const rows = (q.data ?? []).slice(0, limit);
    return (_jsxs(Card, { title: "Economic calendar (US)", actions: limit < 20 ? _jsx(Link, { to: "/news", children: "All \u2192" }) : undefined, children: [_jsx(ErrorText, { error: q.error }), rows.length ? (_jsx("ul", { className: "list news", children: rows.map((e) => {
                    const soon = Date.parse(e.at) - now < 3600_000 && Date.parse(e.at) > now - 600_000;
                    return (_jsxs("li", { className: soon ? "major" : undefined, children: [_jsx(Badge, { kind: e.impact === "High" ? "critical" : "important", children: e.impact.toUpperCase() }), " ", _jsx("b", { children: e.title }), " ", _jsx("span", { className: soon ? "" : "muted", children: countdown(e.at, now) }), _jsxs("div", { className: "muted small", children: [ist(e.at), " \u00B7 forecast ", e.forecast || "–", " \u00B7 previous ", e.previous || "–"] })] }, e.id));
                }) })) : (_jsx(Empty, { children: q.loading ? "Loading…" : "No key US releases in the next 7 days (refreshed hourly)." }))] }));
}
/** Headlines that may move BTC / ETH (engine/agents/news), major ones highlighted. */
export function MarketNews() {
    const [filter, setFilter] = useState("all");
    const [majorOnly, setMajorOnly] = useState(false);
    const q = useQuery(newsPath(filter, majorOnly), { pollMs: 120_000 });
    const now = useNow(60_000);
    return (_jsxs(Card, { title: "News: BTC / ETH movers (24 h)", actions: _jsxs(_Fragment, { children: [_jsx(Tabs, { tabs: TOPICS, value: filter, onChange: setFilter }), _jsxs("label", { className: "small", children: [_jsx("input", { type: "checkbox", checked: majorOnly, onChange: (e) => setMajorOnly(e.target.checked) }), " Major only"] })] }), children: [_jsx(ErrorText, { error: q.error }), q.data?.length ? (_jsx("ul", { className: "list news", children: q.data.map((n) => (_jsxs("li", { className: n.level === "major" ? "major" : undefined, children: [n.critical ? (_jsx(Badge, { kind: "critical", children: "CRITICAL" })) : (n.level === "major" && _jsx(Badge, { kind: "important", children: "MAJOR" })), " ", _jsx(Badge, { kind: TOPIC_KIND[n.topic], children: n.topic }), " ", _jsx("a", { href: safeLink(n.link), target: "_blank", rel: "noopener noreferrer", children: n.title }), _jsxs("div", { className: "muted small", children: [n.source, " \u00B7 ", ago(n.published_at, now), " \u00B7 ", n.terms.slice(0, 5).join(", ")] })] }, n.id))) })) : (_jsx(Empty, { children: q.loading ? "Loading…" : "No market-moving headlines in the last 24 hours." }))] }));
}
