import { jsxs as _jsxs, jsx as _jsx, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { post, } from "../api";
import { Badge, Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
const CI_KIND = {
    success: "ok",
    failure: "critical",
    pending: "important",
};
const STATUS_KIND = {
    pending: "info",
    waiting_flat: "important",
    running: "important",
    done: "ok",
    failed: "critical",
    rolled_back: "critical",
    cancelled: "",
};
const short = (sha) => (sha ?? "").slice(0, 7);
/** Which commits a deploy of `target` brings in (pending is newest first). */
export function includedCommits(pending, target) {
    const i = pending.findIndex((c) => c.sha === target);
    return i < 0 ? [] : pending.slice(i);
}
function Ci({ ci }) {
    return _jsxs(Badge, { kind: CI_KIND[ci ?? ""], children: ["CI ", ci ?? "unknown"] });
}
export function Deployments() {
    const q = useQuery("/deploy", { pollMs: 5000 });
    const [asking, setAsking] = useState(null);
    const [logOf, setLogOf] = useState(null);
    const a = useAction();
    const st = q.data?.state;
    const open = q.data?.requests.find((r) => ["pending", "waiting_flat", "running"].includes(r.status));
    const cancel = (r) => a.run(async () => {
        await post(`/deploy/${r.id}/cancel`);
        toast("ok", "Deploy cancelled");
        q.reload();
    });
    const blocked = (c) => !!open || !st?.deployer_alive || (st.require_ci && c.ci !== "success");
    return (_jsxs("div", { className: "grid", children: [_jsxs(Card, { title: "Server version", children: [_jsx(ErrorText, { error: q.error ?? a.error }), q.data && !st && (_jsx(Empty, { children: "The server's deployer has not reported yet (see SERVER_RUNBOOK, \"Deploying from the app\")." })), st && (_jsxs("dl", { children: [_jsx("dt", { children: "Running" }), _jsxs("dd", { children: [_jsx("code", { children: short(st.head) }), " ", st.recent[0]?.subject] }), _jsx("dt", { children: "Deployer" }), _jsxs("dd", { children: [st.deployer_alive ? (_jsx(Badge, { kind: "ok", children: "online" })) : (_jsx(Badge, { kind: "critical", children: "offline" })), " ", "checked ", time(st.checked_at), st.fetch_error && (_jsxs("span", { className: "error", children: [" ", "\u00B7 git fetch failed: ", st.fetch_error] }))] }), _jsx("dt", { children: "Open positions" }), _jsx("dd", { children: q.data?.open_positions ?? 0 })] })), open && (_jsxs("p", { children: [_jsx(Badge, { kind: STATUS_KIND[open.status], children: open.status.replace("_", " ") }), " ", open.kind, " ", _jsx("code", { children: short(open.target) }), " requested", " ", time(open.requested_at), " ", open.status !== "running" && (_jsx("button", { className: "small", onClick: () => void cancel(open), disabled: a.busy, children: "Cancel" }))] }))] }), st && (_jsx(Card, { title: `Available updates (${st.pending.length})`, children: st.pending.length ? (_jsx("ul", { className: "list", children: st.pending.map((c, i) => (_jsxs("li", { children: [_jsx("code", { children: short(c.sha) }), " ", _jsx("b", { children: c.subject }), " ", _jsx(Ci, { ci: c.ci }), " ", _jsx("span", { className: "muted small", children: time(c.date) }), " ", _jsxs("button", { className: i === 0 ? "small primary" : "small", disabled: blocked(c), onClick: () => setAsking({ kind: "deploy", c }), children: ["Deploy", i === 0 ? " latest" : " up to here"] })] }, c.sha))) })) : (_jsx(Empty, { children: "The server runs the latest commit on main." })) })), st && st.recent.length > 1 && (_jsx(Card, { title: "Roll back", children: _jsx("ul", { className: "list", children: st.recent.slice(1, 8).map((c) => (_jsxs("li", { children: [_jsx("code", { children: short(c.sha) }), " ", c.subject, " ", _jsx("span", { className: "muted small", children: time(c.date) }), " ", _jsx("button", { className: "small", disabled: !!open || !st.deployer_alive, onClick: () => setAsking({ kind: "rollback", c }), children: "Roll back to this" })] }, c.sha))) }) })), _jsx(Card, { title: "History", children: q.data?.requests.length ? (_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "When" }), _jsx("th", { children: "What" }), _jsx("th", { children: "Result" }), _jsx("th", { children: "By" }), _jsx("th", {})] }) }), _jsx("tbody", { children: q.data.requests.map((r) => (_jsxs("tr", { children: [_jsx("td", { children: time(r.requested_at) }), _jsxs("td", { children: [r.kind, " ", _jsx("code", { children: short(r.previous) }), "\u2192", _jsx("code", { children: short(r.target) }), r.when_flat && (_jsx("span", { className: "muted small", children: " (when flat)" }))] }), _jsxs("td", { children: [_jsx(Badge, { kind: STATUS_KIND[r.status], children: r.status.replace("_", " ") }), " ", _jsx("span", { className: "small", children: r.message })] }), _jsx("td", { className: "small", children: requester(r.requested_by) }), _jsx("td", { children: r.log && (_jsx("button", { className: "small", onClick: () => setLogOf(r), children: "Log" })) })] }, r.id))) })] })) : (_jsx(Empty, { children: "No deploys yet." })) }), asking && st && (_jsx(Confirm, { kind: asking.kind, commit: asking.c, included: asking.kind === "deploy"
                    ? includedCommits(st.pending, asking.c.sha)
                    : [], openPositions: q.data?.open_positions ?? 0, onClose: () => setAsking(null), onDone: () => {
                    setAsking(null);
                    q.reload();
                } })), logOf && (_jsxs(Modal, { title: `Deploy #${logOf.id} log`, onClose: () => setLogOf(null), children: [_jsx("pre", { className: "log", children: logOf.log }), _jsx("button", { onClick: () => setLogOf(null), children: "Close" })] }))] }));
}
function Confirm({ kind, commit, included, openPositions, onClose, onDone, }) {
    const [typed, setTyped] = useState("");
    const [whenFlat, setWhenFlat] = useState(openPositions > 0);
    const a = useAction();
    const go = () => a.run(async () => {
        await post("/deploy", {
            kind,
            target: commit.sha,
            when_flat: whenFlat,
            confirm: typed,
        });
        toast("ok", whenFlat
            ? "Deploy queued: it starts when you are flat"
            : "Deploy queued: it starts within a minute");
        onDone();
    });
    return (_jsxs(Modal, { title: kind === "deploy"
            ? `Deploy ${short(commit.sha)}?`
            : `Roll back to ${short(commit.sha)}?`, danger: true, onClose: onClose, children: [included.length > 0 && (_jsxs(_Fragment, { children: [_jsxs("p", { children: ["This deploys ", included.length, " commit(s):"] }), _jsx("ul", { className: "list small", children: included.map((c) => (_jsxs("li", { children: [_jsx("code", { children: short(c.sha) }), " ", c.subject, " ", _jsx(Ci, { ci: c.ci })] }, c.sha))) })] })), kind === "rollback" && (_jsxs("p", { children: ["The server goes back to \u201C", commit.subject, "\u201D. Database changes are not undone."] })), _jsx("p", { className: "muted", children: "Every service is rebuilt and restarted (about 1-3 minutes without the app, agents or alerts). If anything is unhealthy afterwards, the server goes back to the current version on its own." }), openPositions > 0 && (_jsxs("p", { className: "error", children: [openPositions, " position(s) open. Brackets stay on the exchange, but nothing manages them during the restart."] })), _jsxs("label", { className: "row", children: [_jsx("input", { type: "checkbox", checked: whenFlat, onChange: (e) => setWhenFlat(e.target.checked) }), " ", "Deploy only when flat (no open positions)"] }), _jsxs("label", { children: ["Type DEPLOY to confirm", _jsx("input", { "aria-label": "Type DEPLOY", value: typed, onChange: (e) => setTyped(e.target.value), autoComplete: "off" })] }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", disabled: typed !== "DEPLOY" || a.busy, onClick: () => void go(), children: kind === "deploy" ? "Deploy" : "Roll back" }), _jsx("button", { onClick: onClose, children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }));
}
/** "user:vijay" -> "vijay"; "mattermost:<user id>" -> "Mattermost" (the id means nothing to people). */
export function requester(by) {
    if (by.startsWith("mattermost:"))
        return "Mattermost";
    return by.replace(/^user:/, "");
}
