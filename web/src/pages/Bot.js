import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useState } from "react";
import { put } from "../api";
import { Badge, Card, Empty, ErrorText, Modal, Tabs, toast, } from "../components/ui";
import { Inr } from "../components/Inr";
import { RangeBar, rMultiple, rangeProgress } from "../components/RangeBar";
import { ago, fmt, time } from "../format";
import { useAction, useNow, useQuery } from "../hooks";
import { navigate } from "../router";
import { useLive } from "../stream";
import { Link } from "../router";
/** Numeric settings: label, help, min, max, step. */
export const PARAM_FIELDS = [
    [
        "filter_ema_5m",
        "5m trend filter EMA",
        "the 5m close must be on the trend's side of this EMA",
        5,
        200,
        1,
    ],
    [
        "entry_ema_3m",
        "3m entry EMA",
        "the pullback target: entries wait for price to come back to it",
        5,
        200,
        1,
    ],
    [
        "zone_atr",
        "Pullback zone depth (x 5m ATR)",
        "deeper than this and the setup is skipped (trend may be failing)",
        0.1,
        3,
        0.1,
    ],
    [
        "touch_bars",
        "Touch within (1m bars)",
        "how recently price must have touched the zone for READY",
        1,
        30,
        1,
    ],
    [
        "min_rr_after_fees",
        "Minimum R:R after fees",
        "setups below this are skipped",
        0.5,
        5,
        0.1,
    ],
    ["valid_min", "Setup valid for (minutes)", "", 5, 60, 1],
];
/** Problems with the settings, or [] (mirrors the server's ranges). */
export function paramErrors(p) {
    const out = [];
    for (const [k, label, , min, max] of PARAM_FIELDS) {
        const v = Number(p[k]);
        if (!Number.isFinite(v) || v < min || v > max)
            out.push(`${label}: ${min} to ${max}`);
    }
    if (!p.trend_tfs.length)
        out.push("Pick at least one trend timeframe");
    return out;
}
const MODE = {
    off: { kind: "", label: "OFF", hint: "The bot takes no trades." },
    paper: {
        kind: "info",
        label: "PAPER",
        hint: "Simulated on live prices. No orders are sent, your account is untouched.",
    },
    live: {
        kind: "critical",
        label: "LIVE",
        hint: "Real orders on Delta, through Risk. Real money.",
    },
};
/** A PAPER (blue) or LIVE (red) badge. */
export function ModeBadge({ mode }) {
    return _jsx(Badge, { kind: MODE[mode].kind, children: MODE[mode].label });
}
const usd = (v) => {
    const n = Number(v ?? 0);
    return `${n >= 0 ? "+" : "−"}$${Math.abs(n).toFixed(2)}`;
};
const pnlCls = (v) => Number(v ?? 0) > 0 ? "pos" : Number(v ?? 0) < 0 ? "neg" : "";
/** Win rate as "60%" or "—". */
export function winRate(s) {
    return s.closed ? `${Math.round((s.wins / s.closed) * 100)}%` : "—";
}
function Stats({ title, s, max, }) {
    return (_jsxs("dl", { className: "bot-stats", children: [_jsxs("dt", { children: [title, " today"] }), _jsxs("dd", { children: [s.today, " of ", max, " trades \u00B7", " ", _jsxs("span", { className: `inline-inr ${pnlCls(s.today_pnl)}`, children: [usd(s.today_pnl), " ", _jsx(Inr, { usd: s.today_pnl, signed: true })] })] }), _jsxs("dt", { children: [title, " all time"] }), _jsxs("dd", { children: [s.closed, " closed \u00B7 win ", winRate(s), " \u00B7", " ", _jsxs("span", { className: `inline-inr ${pnlCls(s.total_pnl)}`, children: [usd(s.total_pnl), " ", _jsx(Inr, { usd: s.total_pnl, signed: true })] })] })] }));
}
/** Dashboard: the bot's mode, today and the open trade. */
/** Seconds since an agent's last heartbeat, or null when it is not reporting (stopped). */
export function heartbeatAge(h, now = Date.now() / 1000) {
    const ts = Number(h?.ts);
    return h && Number.isFinite(ts) ? Math.max(0, Math.round(now - ts)) : null;
}
/** What is running now: active strategies with their mode, and whether their engine is alive. */
export function RunningNow({ b, compact = false, }) {
    const list = useQuery("/strategies", { pollMs: 30_000 });
    const health = useLive((st) => st.health);
    const engines = {
        setups: {
            label: "bot engine (setups agent)",
            age: heartbeatAge(health.setups),
        },
        strategy_runner: {
            label: "strategy runner",
            age: heartbeatAge(health.strategy_runner),
        },
    };
    const active = [];
    if (b.config.mode !== "off")
        active.push({ name: "pullback", mode: b.config.mode, engine: "setups" });
    for (const s of list.data ?? []) {
        const m = s.has_runner ? runnerMode(s) : "off";
        if (m !== "off")
            active.push({ name: s.name, mode: m, engine: "strategy_runner" });
    }
    const dot = (age) => age === null ? (_jsx("span", { className: "neg", children: "\u25CF not running" })) : (_jsxs("span", { className: "pos", children: ["\u25CF running \u00B7 checked ", age, "s ago"] }));
    if (compact)
        return (_jsx("p", { className: "small", "data-testid": "running-now", children: active.length ? (_jsxs(_Fragment, { children: ["Running:", " ", active.map((x, i) => (_jsxs("span", { children: [i > 0 && ", ", STRATEGY_NAMES[x.name] ?? x.name, " ", _jsx(ModeBadge, { mode: x.mode })] }, x.name)))] })) : (_jsx("span", { className: "muted", children: "No strategy is active (all OFF)." })) }));
    return (_jsxs("div", { className: "running-now", "data-testid": "running-now", children: [_jsx("h4", { children: "Running now" }), active.length ? (_jsx("ul", { className: "list", children: active.map((x) => (_jsxs("li", { children: [_jsx("b", { children: STRATEGY_NAMES[x.name] ?? x.name }), " ", _jsx(ModeBadge, { mode: x.mode }), " ", _jsxs("span", { className: "small", children: [engines[x.engine]?.label, ":", " ", dot(engines[x.engine]?.age ?? null)] })] }, x.name))) })) : (_jsx("p", { className: "muted", children: "No strategy is active: every strategy is OFF. Turn one on in the Strategies tab." })), active.some((x) => (engines[x.engine]?.age ?? null) === null) && (_jsx("p", { className: "error small", children: "An engine is not reporting: its strategies cannot trade. On the server: bash scripts/server.sh status (and up)." }))] }));
}
/** Where an open bot trade stands at `price`: R (profit in multiples of the risk), $ (R x the
 * trade's risk) and how far the price is from the stop (0) to the target (1). */
export function tradeLive(t, price) {
    const dir = t.side === "buy" ? 1 : -1;
    const r = rMultiple(dir, Number(t.entry), Number(t.stop_loss), price) ?? 0;
    return {
        r,
        usd: r * Number(t.risk_usd ?? 0),
        progress: rangeProgress(dir, Number(t.stop_loss), Number(t.take_profit), price),
    };
}
const RESULT = {
    tp: { icon: "✓", label: "target" },
    sl: { icon: "✗", label: "stop" },
    closed: { icon: "■", label: "closed" },
    refused: { icon: "⊘", label: "refused" },
    cancelled: { icon: "○", label: "limit not filled" },
};
/** A limit entry still waiting for its fill. */
export function isWaiting(t) {
    return t.entry_kind === "limit" && !t.filled_at && !t.closed_at;
}
function OpenTrade({ t }) {
    const mark = useLive((s) => s.marks[t.symbol]?.price);
    const waiting = isWaiting(t);
    const now = useNow(15_000);
    const live = mark && !waiting ? tradeLive(t, mark) : null;
    const long = t.side === "buy";
    return (_jsxs("div", { className: "bot-open", "data-testid": "bot-open", children: [_jsxs("div", { className: "bot-open-head", children: [_jsxs("span", { children: [_jsx(ModeBadge, { mode: t.mode }), " ", _jsx("b", { className: long ? "pos" : "neg", children: long ? "LONG" : "SHORT" }), " ", t.size, " ", t.symbol, " @ ", fmt(t.entry)] }), waiting && (_jsxs("span", { className: "small", "data-testid": "bot-waiting", children: [_jsx(Badge, { kind: "info", children: "LIMIT" }), " waiting for ", fmt(t.entry), t.expires_at &&
                                ` · cancels in ${Math.max(0, Math.ceil((Date.parse(t.expires_at) - now) / 60_000))} min`] })), live && (_jsxs("b", { className: pnlCls(live.usd), children: [usd(live.usd), " ", _jsxs("span", { className: "small", children: ["(", live.r >= 0 ? "+" : "−", Math.abs(live.r).toFixed(2), "R)"] }), _jsx("span", { className: "inline-inr", children: _jsx(Inr, { usd: live.usd, signed: true }) })] }))] }), _jsx(RangeBar, { dir: long ? 1 : -1, entry: Number(t.entry), sl: Number(t.stop_loss), tp: Number(t.take_profit), price: mark ?? null, fmt: (v) => fmt(v) })] }));
}
/** Dashboard: the bot at a glance (mode, today, open trades live, last results). */
export function BotCard() {
    const q = useQuery("/bot?limit=8", { pollMs: 30_000 });
    const b = q.data;
    const s = b ? (b.config.mode === "live" ? b.live : b.paper) : null;
    const recent = (b?.trades ?? [])
        .filter((t) => t.closed_at && t.result !== "refused" && t.result !== "cancelled")
        .slice(0, 3);
    return (_jsxs(Card, { title: "Auto-trading bot", actions: _jsx(Link, { to: "/bot", children: "Details \u2192" }), children: [_jsx(ErrorText, { error: q.error }), b && _jsx(RunningNow, { b: b, compact: true }), b && s && (_jsxs(_Fragment, { children: [_jsxs("p", { className: `bot-banner ${b.config.mode}`, children: [_jsx(ModeBadge, { mode: b.config.mode }), " ", MODE[b.config.mode].hint] }), _jsxs("div", { className: "bot-tiles", "data-testid": "bot-tiles", children: [_jsxs("div", { children: [_jsx("span", { className: "small muted", children: "Today" }), _jsx("b", { className: pnlCls(s.today_pnl), children: usd(s.today_pnl) }), _jsx(Inr, { usd: s.today_pnl, signed: true }), _jsxs("span", { className: "bot-dots", "aria-label": `${s.today} of ${b.config.max_trades_day} trades today`, children: [Array.from({ length: b.config.max_trades_day }, (_, i) => (_jsx("i", { className: i < s.today ? "used" : "" }, i))), _jsxs("span", { className: "small muted", children: [" ", s.today, "/", b.config.max_trades_day] })] })] }), _jsxs("div", { children: [_jsx("span", { className: "small muted", children: "All time" }), _jsx("b", { className: pnlCls(s.total_pnl), children: usd(s.total_pnl) }), _jsx(Inr, { usd: s.total_pnl, signed: true }), _jsxs("span", { className: "small muted", children: [s.closed, " closed"] })] }), _jsxs("div", { children: [_jsx("span", { className: "small muted", children: "Win rate" }), _jsx("b", { children: winRate(s) }), _jsxs("span", { className: "small muted", children: [s.wins, " of ", s.closed] })] })] }), b.open.map((t) => (_jsx(OpenTrade, { t: t }, t.id))), recent.length > 0 && (_jsx("ul", { className: "bot-recent", children: recent.map((t) => (_jsxs("li", { children: [_jsx("span", { className: `bot-res ${t.result ?? ""}`, children: RESULT[t.result ?? "closed"]?.icon }), _jsxs("span", { children: [t.side === "buy" ? "LONG" : "SHORT", " ", t.symbol, " ", _jsxs("span", { className: "small muted", children: [RESULT[t.result ?? "closed"]?.label, " \u00B7 ", ago(t.closed_at)] })] }), _jsxs("b", { className: `inline-inr ${pnlCls(t.pnl_usd)}`, children: [usd(t.pnl_usd), _jsx(Inr, { usd: t.pnl_usd, signed: true })] })] }, t.id))) }))] }))] }));
}
function ModeControls({ b, onDone }) {
    const a = useAction();
    const [askLive, setAskLive] = useState(false);
    const set = (mode) => a.run(async () => {
        await put("/bot/config", { mode });
        toast("ok", `Bot: ${MODE[mode].label}`);
        setAskLive(false);
        onDone();
    });
    return (_jsxs(_Fragment, { children: [_jsx("div", { className: "bot-modes", role: "group", "aria-label": "Bot mode", children: ["off", "paper", "live"].map((m) => (_jsx("button", { type: "button", className: `${b.config.mode === m ? `on ${m}` : ""}`, disabled: a.busy || b.config.mode === m, onClick: () => (m === "live" ? setAskLive(true) : void set(m)), children: MODE[m].label }, m))) }), _jsx(ErrorText, { error: a.error }), askLive && (_jsxs(Modal, { title: "Switch the bot to LIVE?", danger: true, onClose: () => setAskLive(false), children: [_jsxs("p", { children: ["The bot will place ", _jsx("b", { children: "real orders" }), " on Delta by itself (market orders with stop-loss and take-profit), up to $", fmt(b.config.risk_usd), " risk per trade and", " ", b.config.max_trades_day, " trades a day. Every order still goes through Risk."] }), _jsx("p", { className: "muted small", children: "You will be asked to confirm with your passkey or authenticator code." }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", disabled: a.busy, onClick: () => void set("live"), children: "Go live" }), _jsx("button", { onClick: () => setAskLive(false), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }))] }));
}
function EntriesForm({ b, onDone }) {
    const [on, setOn] = useState(!!b.config.limit_entries);
    const [mins, setMins] = useState(String(b.config.limit_wait_min ?? 15));
    const a = useAction();
    const changed = on !== !!b.config.limit_entries ||
        Number(mins) !== (b.config.limit_wait_min ?? 15);
    const save = () => a.run(async () => {
        await put("/bot/config", {
            limit_entries: on,
            limit_wait_min: Number(mins),
        });
        toast("ok", "Bot entries saved");
        onDone();
    });
    return (_jsxs("div", { className: "bot-entries", children: [_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: on, onChange: (e) => setOn(e.target.checked), "aria-label": "Limit entries" }), "Also take WAIT setups with a limit order at the entry"] }), _jsx("p", { className: "small muted", children: "READY setups enter at market. With this on, a WAIT setup whose price is still away from the entry gets a limit order there (stop-loss and take-profit attached), so the pullback fills it at a better price. Not filled in time, it is cancelled and does not count as a trade. Turning it on for a live bot asks for your code." }), _jsxs("div", { className: "row", children: [_jsxs("label", { children: ["Cancel if not filled after (min)", _jsx("input", { inputMode: "numeric", value: mins, onChange: (e) => setMins(e.target.value), "aria-label": "Limit wait minutes", disabled: !on })] }), _jsx("button", { type: "button", disabled: a.busy || !changed || !(Number(mins) >= 1 && Number(mins) <= 120), onClick: () => void save(), children: "Save entries" })] }), _jsx(ErrorText, { error: a.error })] }));
}
function CapsForm({ b, onDone }) {
    const [risk, setRisk] = useState(String(b.config.risk_usd ?? ""));
    const [trades, setTrades] = useState(String(b.config.max_trades_day));
    const a = useAction();
    const save = () => a.run(async () => {
        await put("/bot/config", {
            risk_usd: risk,
            max_trades_day: Number(trades),
        });
        toast("ok", "Bot caps saved");
        onDone();
    });
    return (_jsxs("div", { className: "row bot-caps", children: [_jsxs("label", { children: ["Risk per trade ($)", _jsx("input", { inputMode: "decimal", value: risk, onChange: (e) => setRisk(e.target.value), "aria-label": "Risk per trade" })] }), _jsxs("label", { children: ["Trades per day", _jsx("input", { inputMode: "numeric", value: trades, onChange: (e) => setTrades(e.target.value), "aria-label": "Trades per day" })] }), _jsx("button", { type: "button", disabled: a.busy || !(Number(risk) > 0) || !(Number(trades) >= 0), onClick: () => void save(), children: "Save caps" }), _jsx(ErrorText, { error: a.error })] }));
}
function StrategySettings({ b, onDone }) {
    const [p, setP] = useState(b.config.params);
    const a = useAction();
    const errors = paramErrors(p);
    const changed = JSON.stringify(p) !== JSON.stringify(b.config.params);
    const save = (next) => a.run(async () => {
        await put("/bot/config", { params: next });
        toast("ok", "Strategy settings saved");
        onDone();
    });
    const toggle = (list, v) => list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
    return (_jsxs(Card, { title: "Strategy: trend-following pullback", children: [_jsxs("p", { className: "small muted", children: ["Used by the bot and by the setups (/entry and the posted ones). Trades only when the trend timeframes agree, enters on a pullback to the 3m EMA. Stop-loss and take-profit come from the Risk page.", " ", b.config.mode === "live"
                        ? "The bot is LIVE: saving asks you to confirm."
                        : "Saving takes effect within a minute."] }), _jsxs("fieldset", { children: [_jsx("legend", { children: "Trend timeframes (must agree)" }), ["15m", "1h", "4h", "1d"].map((tf) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: p.trend_tfs.includes(tf), onChange: () => setP({ ...p, trend_tfs: toggle(p.trend_tfs, tf) }) }), " ", tf] }, tf)))] }), _jsxs("fieldset", { children: [_jsx("legend", { children: "Direction" }), ["both", "long", "short"].map((d) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "radio", name: "direction", checked: p.direction === d, onChange: () => setP({ ...p, direction: d }) }), " ", d === "both"
                                ? "Long and short"
                                : d === "long"
                                    ? "Long only"
                                    : "Short only"] }, d)))] }), _jsxs("fieldset", { children: [_jsx("legend", { children: "Symbols (none ticked = all)" }), b.symbols_available.map((sym) => (_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: p.symbols.includes(sym), onChange: () => setP({ ...p, symbols: toggle(p.symbols, sym) }) }), " ", sym] }, sym)))] }), _jsx("div", { className: "bot-params", children: PARAM_FIELDS.map(([k, label, help, min, max, step]) => (_jsxs("label", { children: [label, _jsx("input", { type: "number", min: min, max: max, step: step, value: String(p[k]), "aria-label": label, onChange: (e) => setP({ ...p, [k]: Number(e.target.value) }) }), help && _jsx("span", { className: "muted small", children: help })] }, k))) }), errors.map((e) => (_jsx("p", { className: "error small", children: e }, e))), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", disabled: !changed || errors.length > 0 || a.busy, onClick: () => void save(p), children: "Save settings" }), _jsx("button", { disabled: a.busy, onClick: () => setP(b.config.params), children: "Undo changes" }), _jsx("button", { disabled: a.busy, onClick: () => setP(b.param_defaults), children: "Defaults" })] }), _jsx(ErrorText, { error: a.error })] }));
}
/** Display names (the code name stays the same). */
export const STRATEGY_NAMES = {
    pullback: "Pullback (bot)",
    mtf_trend: "MTF trend",
    ob_bands: "OB bands (uses vj_bayes_ob)",
    ob_zones_7m: "OB zones, 7m entries",
};
/** A runner strategy's state as the library's mode. */
export function runnerMode(s) {
    if (s.paused)
        return "off";
    if (s.state === "paper")
        return "paper";
    if (s.state === "live" || s.state === "live_small")
        return "live";
    return "off";
}
function ModeButtons({ mode, busy, onPick, }) {
    return (_jsx("div", { className: "bot-modes", role: "group", "aria-label": "Mode", children: ["off", "paper", "live"].map((m) => (_jsx("button", { type: "button", className: mode === m ? `on ${m}` : "", disabled: busy || mode === m, onClick: () => onPick(m), children: MODE[m].label }, m))) }));
}
function RunnerStrategy({ s, stats, live, onDone, }) {
    const a = useAction();
    const [askLive, setAskLive] = useState(false);
    const mode = runnerMode(s);
    const pick = (m) => m === "live"
        ? setAskLive(true)
        : a.run(async () => {
            await put(`/strategies/${s.name}/state`, m === "off" ? { paused: true } : { state: "paper", paused: false });
            toast("ok", `${STRATEGY_NAMES[s.name] ?? s.name}: ${MODE[m].label}`);
            onDone();
        });
    const goLive = () => a.run(async () => {
        await put(`/strategies/${s.name}/state`, {
            state: "live",
            paused: false,
        });
        toast("ok", `${STRATEGY_NAMES[s.name] ?? s.name}: LIVE`);
        setAskLive(false);
        onDone();
    });
    return (_jsxs(Card, { title: STRATEGY_NAMES[s.name] ?? s.name, actions: _jsx("button", { className: "small", onClick: () => navigate(`/strategies/${s.name}`), children: "Settings & backtest \u2192" }), children: [s.description && _jsx("p", { className: "small muted", children: s.description }), _jsx(ModeButtons, { mode: mode, busy: a.busy, onPick: pick }), _jsxs("p", { className: "small muted", children: [mode === "paper"
                        ? live
                            ? "Paper: simulated on live prices, no orders (results below)."
                            : "Paper: trades the testnet (demo) exchange."
                        : mode === "live"
                            ? "LIVE: real orders through Risk, sized by its own risk % setting."
                            : "Off: takes no new trades (a position it holds is still looked after).", stats
                        ? ` Paper results: ${stats.closed} closed, win ${winRate(stats)}, ${usd(stats.total_pnl)}.`
                        : ""] }), _jsx(ErrorText, { error: a.error }), askLive && (_jsxs(Modal, { title: `Switch ${STRATEGY_NAMES[s.name] ?? s.name} to LIVE?`, danger: true, onClose: () => setAskLive(false), children: [_jsxs("p", { children: ["It will place ", _jsx("b", { children: "real orders" }), " on Delta by itself, through Risk, sized by its own settings. Only one strategy may trade a symbol at a time."] }), _jsx("p", { className: "muted small", children: "You will be asked to confirm with your passkey or authenticator code." }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "danger", disabled: a.busy, onClick: () => void goLive(), children: "Go live" }), _jsx("button", { onClick: () => setAskLive(false), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }))] }));
}
function StrategyLibrary({ b, onDone }) {
    const list = useQuery("/strategies", { pollMs: 30_000 });
    const cfg = useQuery("/app-config");
    const [open, setOpen] = useState(false);
    const live = cfg.data ? cfg.data.env !== "testnet" : true;
    const pb = b.by_strategy?.pullback;
    return (_jsxs(_Fragment, { children: [_jsxs(Card, { title: STRATEGY_NAMES.pullback, actions: _jsx("button", { className: "small", onClick: () => setOpen((o) => !o), children: open ? "Hide settings" : "Pullback settings" }), children: [_jsxs("p", { className: "small muted", children: ["Trend-following pullback: trades when the trend timeframes agree, enters on a pullback to the 3m EMA. Uses the bot caps (risk per trade, trades per day).", pb
                                ? ` Paper results: ${pb.closed} closed, win ${winRate(pb)}, ${usd(pb.total_pnl)}.`
                                : ""] }), _jsx(ModeControls, { b: b, onDone: onDone })] }), open && (_jsx(StrategySettings, { b: b, onDone: onDone }, JSON.stringify(b.config.params))), _jsx(ErrorText, { error: list.error }), list.data
                ?.filter((s) => s.has_runner)
                .map((s) => (_jsx(RunnerStrategy, { s: s, stats: b.by_strategy?.[s.name], live: live, onDone: () => {
                    list.reload();
                    onDone();
                } }, s.name)))] }));
}
const BOT_TABS = [
    ["overview", "Overview"],
    ["strategies", "Strategies"],
    ["trades", "Trades"],
];
export function BotPage() {
    const q = useQuery("/bot?limit=200", { pollMs: 30_000 });
    const b = q.data;
    const [tab, setTab] = useState("overview");
    return (_jsxs(_Fragment, { children: [_jsx(Tabs, { tabs: BOT_TABS, value: tab, onChange: setTab }), _jsxs("div", { className: "grid", children: [tab === "strategies" && b && (_jsx(StrategyLibrary, { b: b, onDone: q.reload })), tab === "overview" && (_jsxs(Card, { title: "Auto-trading bot", children: [_jsx(ErrorText, { error: q.error }), b && (_jsxs(_Fragment, { children: [_jsx(RunningNow, { b: b }), _jsx("h4", { children: "Pullback (bot)" }), _jsxs("p", { className: `bot-banner big ${b.config.mode}`, children: [_jsx(ModeBadge, { mode: b.config.mode }), " ", MODE[b.config.mode].hint] }), _jsxs("p", { className: "small muted", children: ["Caps: $", fmt(b.config.risk_usd), " risk per trade \u00B7", " ", b.config.max_trades_day, " trades a day \u00B7 confirmed (READY) entries \u00B7 one trade per symbol \u00B7 your Risk page daily loss \u00B7 nothing while the kill switch is on. Strategy: trend-following pullback (1h + 4h trend, entry on the 3m EMA 20). Changed", " ", time(b.config.updated_at), " by ", b.config.updated_by, "."] }), _jsx(Stats, { title: "Paper", s: b.paper, max: b.config.max_trades_day }), _jsx(Stats, { title: "Live", s: b.live, max: b.config.max_trades_day }), _jsx(ModeControls, { b: b, onDone: q.reload }), _jsx(CapsForm, { b: b, onDone: q.reload }, `${String(b.config.risk_usd)}-${b.config.max_trades_day}`), _jsx(EntriesForm, { b: b, onDone: q.reload }, `${String(b.config.limit_entries)}-${b.config.limit_wait_min}`), _jsx("p", { className: "small muted", children: "Also from Mattermost: /bot off \u00B7 /bot paper \u00B7 /bot live (code) \u00B7 /bot risk N \u00B7 /bot trades N." })] }))] })), tab === "trades" && (_jsx(Card, { title: "Trades", children: b?.trades.length ? (_jsx("div", { className: "scroll", children: _jsxs("table", { "data-testid": "bot-trades", children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Opened" }), _jsx("th", {}), _jsx("th", { children: "Trade" }), _jsx("th", { className: "num", children: "Entry" }), _jsx("th", { className: "num", children: "SL / TP" }), _jsx("th", { children: "Result" }), _jsx("th", { className: "num", children: "PnL" })] }) }), _jsx("tbody", { children: b.trades.map((t) => (_jsxs("tr", { children: [_jsx("td", { className: "small", children: time(t.opened_at) }), _jsx("td", { children: _jsx(ModeBadge, { mode: t.mode }) }), _jsxs("td", { children: [_jsx("span", { className: t.side === "buy" ? "pos" : "neg", children: t.side === "buy" ? "LONG" : "SHORT" }), " ", t.size, " ", t.symbol, _jsx("div", { className: "muted small", children: STRATEGY_NAMES[t.strategy ?? "pullback"] ??
                                                                t.strategy })] }), _jsx("td", { className: "num", children: fmt(t.entry) }), _jsxs("td", { className: "num small", children: [fmt(t.stop_loss), " / ", fmt(t.take_profit)] }), _jsxs("td", { className: "small", children: [t.result === null
                                                            ? isWaiting(t)
                                                                ? "limit waiting"
                                                                : "open"
                                                            : {
                                                                tp: "take-profit",
                                                                sl: "stop-loss",
                                                                closed: "closed",
                                                                refused: "refused",
                                                                cancelled: "limit not filled",
                                                            }[t.result], t.entry_kind === "limit" ? " · limit entry" : "", t.note ? ` · ${t.note}` : ""] }), _jsx("td", { className: `num ${pnlCls(t.pnl_usd)}`, children: t.pnl_usd === null ? "—" : usd(t.pnl_usd) })] }, t.id))) })] }) })) : (_jsx(Empty, { children: "No bot trades yet." })) }))] })] }));
}
