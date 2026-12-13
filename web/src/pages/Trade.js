import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useEffect, useMemo, useState } from "react";
import { QuickTrade, useIsPhone } from "./QuickTrade";
import { RiskFixes } from "../components/RiskFixes";
import { newKey, post, } from "../api";
import { KINDS, buildOrder, emptyTicket, hasLimit, isStop, needsSecondConfirm, notional, positionEffect, roundToTick, takeProfitForRatio, } from "../calc";
import { Badge, Card, ErrorText, Modal, Tabs, toast } from "../components/ui";
import { fmt, num, pct, price, rate } from "../format";
import { useAction, useDebounced, useMark, useQuery } from "../hooks";
import { Link, navigate } from "../router";
import { Charts } from "./Charts";
import { BracketLeg, CostSummary, RewardRiskRow, Sizing, } from "../components/TicketCalc";
import { loadPrefs, savePrefs } from "../ticketPrefs";
import { FillsTable, OrdersTable } from "./History";
import { Orders } from "./Orders";
import { Positions } from "./Positions";
const MOBILE_TABS = [
    ["chart", "Chart"],
    ["trade", "Trade"],
    ["book", "Book"],
    ["positions", "Positions"],
];
const VIEW_KEY = "ta.trade.view"; // phones: "quick" (default) or "advanced"
/** Phones get Quick Trade (placing and checking orders); "Advanced" is the full screen. */
export function Trade({ cfg, symbol }) {
    const phone = useIsPhone();
    const [view, setView] = useState(() => {
        try {
            return localStorage.getItem(VIEW_KEY) ?? "quick";
        }
        catch {
            return "quick";
        }
    });
    const pick = (v) => {
        setView(v);
        try {
            localStorage.setItem(VIEW_KEY, v);
        }
        catch {
            /* ignore */
        }
    };
    if (phone && view !== "advanced")
        return _jsx(QuickTrade, { cfg: cfg, symbol: symbol, onAdvanced: () => pick("advanced") });
    return _jsx(TradeFull, { cfg: cfg, symbol: symbol, onQuick: phone ? () => pick("quick") : undefined });
}
function TradeFull({ cfg, symbol, onQuick }) {
    const [mtab, setMtab] = useState("chart");
    const products = useQuery("/market/products");
    const sym = symbol ?? cfg.symbols[0] ?? "";
    const product = products.data?.find((p) => p.symbol === sym);
    // the bracket (stop-loss / take-profit) starts on: see autoSl / autoTp below
    const [draft, setT] = useState(() => ({
        ...emptyTicket(sym),
        bracket: true,
    }));
    const t0 = useMemo(() => ({ ...draft, symbol: sym }), [draft, sym]);
    const quote = useQuery(sym ? `/market/quote/${encodeURIComponent(sym)}` : null, { pollMs: 5000 });
    const liveMark = useMark(sym);
    const mark = liveMark ?? num(quote.data?.mark_price) ?? null;
    const entryRef = (hasLimit(t0.kind) ? num(t0.limitPrice) : null) ??
        (isStop(t0.kind) ? num(t0.stopPrice) : null) ??
        mark;
    const calcEntry = entryRef && entryRef > 0 ? entryRef : null;
    const [prefs, setPrefsState] = useState(loadPrefs);
    const setPrefs = (p) => {
        setPrefsState(p);
        savePrefs(p);
    };
    const lot = prefs.lot[sym] ?? 1;
    // stop-loss / take-profit defaults from the Risk page; the ratio can be changed for this
    // ticket only (the default stays on the Risk page)
    const limits = useQuery(sym ? `/risk-limits?symbol=${encodeURIComponent(sym)}` : null);
    const [rrOverride, setRrOverride] = useState(null);
    // the size starts at the Risk page's default order size until you change it
    const [sizeTouched, setSizeTouched] = useState(false);
    const defaultSize = Math.max(0, Math.floor(Number(limits.data?.default_order_size) || 0));
    // a per-symbol preset in points (Risk page table) replaces the stop % and R:R
    const presets = useQuery("/bracket-presets");
    const preset = presets.data?.presets.find((p) => p.symbol === sym);
    const presetStop = num(preset?.stop_points) ?? 0;
    const presetTarget = num(preset?.target_points) ?? 0;
    const rr = rrOverride ??
        (presetStop > 0 && presetTarget > 0 ? presetTarget / presetStop : num(limits.data?.reward_risk) || 2);
    const defaultStopPct = num(limits.data?.default_stop_pct);
    // The bracket starts on. Its stop-loss sits at the Risk page's default distance from the
    // entry (a market order's entry is the live mark) until a stop is typed by hand; the
    // take-profit follows the stop and the ratio until one is typed by hand. Reduce-only
    // (closing) orders never carry a bracket.
    const [slManual, setSlManual] = useState(false);
    const [tpManual, setTpManual] = useState(false);
    const bracketOn = t0.bracket && !t0.reduceOnly;
    const stopDist = presetStop > 0 ? presetStop : calcEntry && defaultStopPct ? (calcEntry * defaultStopPct) / 100 : 0;
    const autoSl = bracketOn && !slManual && calcEntry && stopDist > 0
        ? roundToTick(t0.side === "buy" ? calcEntry - stopDist : calcEntry + stopDist, product?.tick_size)
        : null;
    const stopLoss = autoSl ?? t0.stopLoss;
    const autoTp = prefs.autoTp &&
        !tpManual &&
        bracketOn &&
        calcEntry &&
        Number(stopLoss) > 0 &&
        Number(stopLoss) !== calcEntry
        ? roundToTick(presetTarget > 0 && rrOverride === null && !slManual
            ? t0.side === "buy"
                ? calcEntry + presetTarget
                : calcEntry - presetTarget
            : takeProfitForRatio(calcEntry, Number(stopLoss), rr), product?.tick_size)
        : null;
    const t = useMemo(() => ({
        ...t0,
        size: !sizeTouched && defaultSize > 0 ? String(defaultSize) : t0.size,
        bracket: bracketOn,
        stopLoss,
        takeProfit: autoTp ?? t0.takeProfit,
    }), [t0, bracketOn, stopLoss, autoTp, sizeTouched, defaultSize]);
    const built = useMemo(() => buildOrder(t, mark), [t, mark]);
    const bodyKey = built.body ? JSON.stringify(built.body) : null;
    const debouncedKey = useDebounced(bodyKey, 400);
    const [recheck, setRecheck] = useState(0); // bump to re-run the preview after a fix
    const [pv, setPv] = useState(null);
    // The review is a snapshot: the automatic SL/TP follow the live price, but what you
    // confirm is exactly what was shown when you clicked Review.
    const [review, setReview] = useState(null);
    // only show the preview that matches the ticket as it is now
    const preview = pv && pv.key === bodyKey ? pv.p : null;
    const previewErr = pv && pv.key === bodyKey ? pv.err : null;
    useEffect(() => {
        if (!debouncedKey)
            return;
        let stale = false;
        post("/orders/preview", JSON.parse(debouncedKey), {
            noStepUp: true,
        })
            .then((p) => !stale && setPv({ key: debouncedKey, p, err: null }))
            .catch((e) => !stale && setPv({ key: debouncedKey, p: null, err: e.message }));
        return () => {
            stale = true;
        };
    }, [debouncedKey, recheck]);
    const set = (k, v) => setT((x) => ({ ...x, [k]: v }));
    const tick = product?.tick_size;
    const fillPrice = (k) => mark && set(k, String(mark));
    const setStopLoss = (v) => {
        set("stopLoss", v);
        setSlManual(true);
        setTpManual(false);
    };
    const calc = {
        stop: num(t.stopLoss),
        product,
        leverage: num(quote.data?.leverage),
        entry: calcEntry,
        available: num(quote.data?.available_margin),
        long: t.side === "buy",
        postOnly: t.postOnly,
    };
    const sizeN = /^\d+$/.test(t.size.trim()) ? Number(t.size) : 0;
    const pick = (p) => {
        if (!hasLimit(t.kind))
            set("kind", "limit");
        set("limitPrice", p);
    };
    const goTicket = (side) => {
        set("side", side);
        setMtab("trade");
        window.scrollTo({ top: 0 });
    };
    return (_jsxs("div", { className: "trade-screen", "data-mtab": mtab, children: [_jsx("div", { className: "ts-strip", children: _jsx(MarketStrip, { sym: sym, products: products.data, q: quote.data, mark: mark, tick: tick }) }), product && !product.streamed && (_jsxs("p", { className: "warn ts-note", children: ["No market data is recorded for ", sym, " (not in MD_SYMBOLS): Risk will reject orders without a fresh mark price."] })), _jsx(ErrorText, { error: quote.error }), onQuick && (_jsx("button", { type: "button", className: "ts-quick small", onClick: onQuick, children: "\u2190 Quick trade" })), _jsx("div", { className: "ts-mtabs seg", role: "tablist", "aria-label": "Trade sections", children: MOBILE_TABS.map(([k, label]) => (_jsx("button", { type: "button", role: "tab", "aria-selected": mtab === k, className: mtab === k ? "on" : "", onClick: () => setMtab(k), children: label }, k))) }), _jsx("div", { className: "ts-chart", children: _jsx(Charts, { cfg: cfg, symbol: sym, embedded: true }) }), _jsxs("div", { className: "ts-book", children: [_jsx(Card, { title: "Order book", children: _jsx(OrderBook, { symbol: sym, mark: mark, tick: tick, onPick: pick }) }), _jsx(Card, { title: "Recent trades", children: _jsx(RecentTrades, { symbol: sym, tick: tick }) })] }), _jsx("div", { className: "ts-ticket", children: _jsx(Card, { title: "Order ticket", children: _jsxs("form", { className: "ticket", onSubmit: (e) => {
                            e.preventDefault();
                            if (built.body)
                                setReview({
                                    body: built.body,
                                    preview,
                                    estNotional: calcEntry
                                        ? notional(sizeN, calcEntry, product)
                                        : null,
                                });
                        }, children: [_jsxs("div", { className: "tk-col tk-setup", children: [_jsx("div", { className: "seg", role: "radiogroup", "aria-label": "Side", children: ["buy", "sell"].map((s) => (_jsx("button", { type: "button", role: "radio", "aria-checked": t.side === s, className: t.side === s ? `on ${s}` : "", onClick: () => set("side", s), children: s === "buy" ? "Buy / Long" : "Sell / Short" }, s))) }), _jsx(LeverageControl, { symbol: sym, quote: quote.data, product: product, onChanged: quote.reload }), _jsxs("label", { children: ["Order type", _jsx("select", { name: "kind", value: t.kind, onChange: (e) => set("kind", e.target.value), children: KINDS.map(([k, label]) => (_jsx("option", { value: k, children: label }, k))) })] }), isStop(t.kind) && (_jsxs("label", { children: ["Trigger price", _jsxs("span", { className: "with-btn", children: [_jsx("input", { name: "stop_price", inputMode: "decimal", value: t.stopPrice, onChange: (e) => set("stopPrice", e.target.value) }), _jsx("button", { type: "button", onClick: () => fillPrice("stopPrice"), children: "Mark" })] })] })), isStop(t.kind) && (_jsxs("label", { children: ["Trigger on", _jsxs("select", { value: t.triggerMethod, onChange: (e) => set("triggerMethod", e.target.value), children: [_jsx("option", { value: "", children: "exchange default" }), _jsx("option", { value: "mark_price", children: "mark price" }), _jsx("option", { value: "last_traded_price", children: "last traded price" })] })] })), hasLimit(t.kind) && (_jsxs("label", { children: ["Limit price", _jsxs("span", { className: "with-btn", children: [_jsx("input", { name: "limit_price", inputMode: "decimal", value: t.limitPrice, onChange: (e) => set("limitPrice", e.target.value) }), _jsx("button", { type: "button", onClick: () => fillPrice("limitPrice"), children: "Mark" })] })] })), t.kind === "limit" && (_jsxs("div", { className: "row", children: [_jsxs("label", { className: "inline", children: ["Time in force", _jsxs("select", { value: t.tif, onChange: (e) => set("tif", e.target.value), children: [_jsx("option", { value: "gtc", children: "GTC" }), _jsx("option", { value: "ioc", children: "IOC" })] })] }), _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: t.postOnly, onChange: (e) => set("postOnly", e.target.checked) }), " ", "Post-only"] })] }))] }), _jsx("div", { className: "tk-col tk-size", children: _jsx(Sizing, { c: calc, size: t.size, onSize: (v) => {
                                        setSizeTouched(true);
                                        set("size", v);
                                    }, lot: lot, onLot: (n) => setPrefs({ ...prefs, lot: { ...prefs.lot, [sym]: n } }) }) }), _jsxs("div", { className: "tk-col tk-protect", children: [_jsxs("div", { className: "row", children: [_jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: t.reduceOnly, onChange: (e) => set("reduceOnly", e.target.checked) }), " ", "Reduce-only"] }), _jsxs("label", { className: "check", children: [_jsx("input", { type: "checkbox", checked: t.bracket, disabled: t0.reduceOnly, title: t0.reduceOnly
                                                            ? "Reduce-only orders close a position: no bracket"
                                                            : undefined, onChange: (e) => {
                                                            set("bracket", e.target.checked);
                                                            setSlManual(false);
                                                            setTpManual(false);
                                                        } }), " ", "Bracket (TP / SL)"] })] }), t.bracket && (_jsxs("div", { className: "bracket", children: [_jsx(BracketLeg, { kind: "tp", c: calc, size: sizeN, value: t.takeProfit, onPrice: (v) => {
                                                    setTpManual(true);
                                                    set("takeProfit", v);
                                                } }), _jsx(BracketLeg, { kind: "sl", c: calc, size: sizeN, value: t.stopLoss, onPrice: setStopLoss }), _jsx(RewardRiskRow, { c: calc, takeProfit: num(t.takeProfit), rr: rr, autoTp: prefs.autoTp, onPrefs: (p) => {
                                                    setTpManual(false);
                                                    if (p.rr !== rr)
                                                        setRrOverride(p.rr);
                                                    setPrefs({ ...prefs, autoTp: p.autoTp });
                                                }, defaultStopPct: defaultStopPct, onDefaultStop: () => {
                                                    // back to the automatic stop at the default distance
                                                    setSlManual(false);
                                                    setTpManual(false);
                                                } })] }))] }), _jsxs("div", { className: "tk-col tk-confirm", children: [_jsx(CostSummary, { c: calc, size: sizeN }), built.errors.length > 0 && t.size !== "" && (_jsx("ul", { className: "errors", children: built.errors.map((e) => (_jsx("li", { children: e }, e))) })), built.warnings.map((w) => (_jsx("p", { className: "warn", children: w }, w))), _jsxs("button", { type: "submit", className: `primary ${t.side}`, disabled: !built.body, children: ["Review ", t.side, " order"] }), _jsxs("div", { className: "tk-preview", children: [_jsx(RiskFixes, { preview: preview, quote: quote.data, symbol: sym, onChanged: () => {
                                                    quote.reload();
                                                    setRecheck((n) => n + 1);
                                                } }), preview ? (_jsx(PreviewView, { p: preview, tick: tick })) : (_jsx("p", { className: "muted small", children: previewErr ??
                                                    "Fill in the ticket to see costs and risk checks." }))] })] })] }) }) }), _jsx("div", { className: "ts-bottom", children: _jsx(TradeTabs, {}) }), _jsxs("div", { className: "ts-mbar", "aria-label": "Quick order", children: [_jsx("button", { type: "button", className: "buy", onClick: () => goTicket("buy"), children: "Buy / Long" }), _jsx("button", { type: "button", className: "sell", onClick: () => goTicket("sell"), children: "Sell / Short" })] }), review && (_jsx(ReviewDialog, { body: review.body, preview: review.preview, estNotional: review.estNotional, cfg: cfg, tick: tick, onClose: () => setReview(null) }))] }));
}
/** Delta-style header strip: symbol, big mark price, 24h stats, funding. */
function MarketStrip({ sym, products, q, mark, tick, }) {
    const ch = num(q?.change_24h_pct);
    const dir = ch === null ? "" : ch < 0 ? "neg" : "pos";
    return (_jsxs("div", { className: "market-strip", "data-testid": "market-strip", children: [_jsxs("select", { "aria-label": "Symbol", className: "strip-symbol", value: sym, onChange: (e) => navigate(`/trade/${encodeURIComponent(e.target.value)}`), children: [!products?.some((p) => p.symbol === sym) && (_jsx("option", { value: sym, children: sym })), products?.map((p) => (_jsxs("option", { value: p.symbol, children: [p.symbol, p.streamed ? "" : " (no market data)"] }, p.symbol)))] }), _jsx("span", { className: `strip-price ${dir}`, "data-testid": "mark", children: price(mark, tick) }), _jsx(Stat, { label: "24h change (mark)", value: pct(q?.change_24h_pct), cls: dir }), _jsx(Stat, { label: "Last traded", value: price(q?.last_price, tick), wrap: "desk" }), _jsx(Stat, { label: "Bid / Ask", value: `${price(q?.best_bid, tick)} / ${price(q?.best_ask, tick)}` }), _jsx(Stat, { label: "24h high", value: price(q?.high_24h, tick) }), _jsx(Stat, { label: "24h low", value: price(q?.low_24h, tick) }), _jsx(Stat, { label: "24h vol (contracts)", value: fmt(q?.volume_24h, 0), wrap: "desk" }), _jsx(Stat, { wrap: "desk", label: "Funding", value: `${rate(q?.funding_rate)}${q?.next_funding_at ? " · " + countdown(q.next_funding_at) : ""}` })] }));
}
function Stat({ label, value, cls = "", wrap = "", }) {
    return (_jsxs("span", { className: `stat ${wrap}`, children: [_jsx("span", { className: "muted small", children: label }), _jsx("span", { className: cls, children: value })] }));
}
/** "03h:17m" until an ISO time (or "now"). */
export function countdown(iso, nowMs = Date.now()) {
    const s = Math.max(0, Math.floor((new Date(iso).getTime() - nowMs) / 1000));
    if (!Number.isFinite(s) || s === 0)
        return "now";
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    return `${String(h).padStart(2, "0")}h:${String(m).padStart(2, "0")}m`;
}
function RecentTrades({ symbol, tick, }) {
    const q = useQuery(symbol ? `/market/trades/${encodeURIComponent(symbol)}?limit=9` : null, { pollMs: 3000 });
    if (!q.data?.length)
        return _jsx("p", { className: "muted small", children: "No public trades recorded yet." });
    return (_jsx("div", { className: "order-book", "data-testid": "recent-trades", children: _jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Price" }), _jsx("th", { className: "num", children: "Size" }), _jsx("th", { className: "num", children: "Time" })] }) }), _jsx("tbody", { children: q.data.map((x, i) => (_jsxs("tr", { children: [_jsxs("td", { className: x.side === "buy" ? "pos" : "neg", children: [price(x.price, tick), " ", x.side === "buy" ? "↗" : "↘"] }), _jsx("td", { className: "num", children: fmt(x.size, 0) }), _jsx("td", { className: "num muted", children: new Date(x.ts).toLocaleTimeString([], { hour12: false }) })] }, `${x.ts}${i}`))) })] }) }));
}
const LEV_PRESETS = [1, 2, 3, 5, 10, 15, 20, 25, 50, 100];
function LeverageControl({ symbol, quote, product, onChanged, }) {
    const [open, setOpen] = useState(false);
    const [value, setValue] = useState("");
    const riskMax = num(quote?.risk_max_leverage ?? null);
    const a = useAction();
    const submit = () => a.run(async () => {
        const r = await post("/leverage?wait_s=8", {
            symbol,
            leverage: value.trim(),
        });
        if (r.status === "done")
            toast("ok", `Leverage for ${symbol} set to ${value}x`);
        else if (r.status === "rejected")
            toast("error", `Leverage rejected: ${r.reject_reason}`);
        else
            toast("info", `Leverage change ${r.status}`);
        setOpen(false);
        onChanged();
    });
    return (_jsxs("div", { className: "lev", children: [_jsxs("button", { type: "button", className: "lev-btn", "aria-label": "Change leverage", onClick: () => (setValue(String(num(quote?.leverage) ?? "")),
                    setOpen(true)), children: [_jsx("span", { className: "muted", children: "Leverage" }), _jsxs("span", { children: [_jsx("b", { "data-testid": "leverage", children: quote?.leverage ? `${fmt(quote.leverage, 0)}x` : "—" }), " ", _jsxs("span", { className: "muted small", children: ["(", quote?.leverage_source ?? "…", ")"] }), " ", "\u25BE"] })] }), open && (_jsxs(Modal, { title: `Leverage for ${symbol}`, onClose: () => setOpen(false), children: [_jsx("div", { className: "lev-presets", role: "group", "aria-label": "Leverage presets", children: LEV_PRESETS.filter((x) => x <= (num(product?.max_leverage) ?? 100)).map((x) => {
                            const over = riskMax !== null && x > riskMax;
                            return (_jsxs("button", { type: "button", className: Number(value) === x ? "on" : "", disabled: over, title: over ? `Above your Risk limit (${riskMax}x)` : undefined, onClick: () => setValue(String(x)), children: [x, "x"] }, x));
                        }) }), _jsxs("label", { children: ["Leverage", _jsx("input", { autoFocus: true, inputMode: "decimal", value: value, onChange: (e) => setValue(e.target.value) })] }), _jsxs("p", { className: "small", "data-testid": "lev-impact", children: [Number(value) > 0 ? (_jsxs(_Fragment, { children: ["At ", value, "x a ", _jsxs("b", { children: [fmt(100 / Number(value), 2), "%"] }), " move uses up the margin; liquidation \u2248", " ", _jsxs("b", { children: [fmt(Math.max(0, 100 / Number(value) -
                                                (num(product?.maintenance_margin_pct) ?? 0)), 2), "%"] }), " ", "from entry."] })) : ("Pick a leverage."), _jsx("br", {}), _jsxs("span", { className: "muted", children: ["Delta allows up to ", fmt(product?.max_leverage, 0), "x; your Risk limit is ", riskMax !== null ? `${riskMax}x` : "—", " (change it on the Risk page)."] })] }), riskMax !== null && Number(value) > riskMax && (_jsxs("p", { className: "error", children: [value, "x is above your Risk limit of ", riskMax, "x: Risk will refuse it."] })), _jsx("p", { className: "muted small", children: "Changing leverage asks you to confirm it's you." }), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", disabled: a.busy || !(Number(value) > 0), onClick: () => void submit(), children: "Set leverage" }), _jsx("button", { onClick: () => setOpen(false), children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] }))] }));
}
export function PreviewView({ p, tick, }) {
    return (_jsxs("div", { className: "preview", children: [_jsxs("h4", { children: ["Risk check:", " ", p.risk.approved ? (_jsx(Badge, { kind: "ok", children: "would pass" })) : (_jsx(Badge, { kind: "critical", children: "would be rejected" }))] }), !p.risk.approved && p.risk.reason && (_jsx("p", { className: "error small", children: p.risk.reason })), p.step_up_required && (_jsxs("p", { className: "warn", children: ["Above ", fmt(p.stepup_threshold, 0), " USD: you will confirm twice and", " ", p.stepped_up ? "may" : "will", " be asked for a code or passkey."] })), _jsxs("details", { className: "preview-more", children: [_jsx("summary", { children: "Costs and all checks" }), _jsxs("dl", { children: [_jsx("dt", { children: "Price used" }), _jsxs("dd", { children: [price(p.price, tick), " ", _jsxs("span", { className: "muted small", children: ["(", p.price_source, ")"] })] }), _jsx("dt", { children: "Notional" }), _jsxs("dd", { "data-testid": "notional", children: [fmt(p.notional), " USD"] }), _jsx("dt", { children: "Leverage" }), _jsxs("dd", { children: [fmt(p.leverage, 0), "x", " ", _jsxs("span", { className: "muted small", children: ["(", p.leverage_source, ")"] })] }), _jsx("dt", { children: "Est. margin" }), _jsx("dd", { "data-testid": "margin", children: fmt(p.margin) }), _jsxs("dt", { children: ["Est. fee (", p.fee_role, ")"] }), _jsxs("dd", { children: [fmt(p.fee, 4), " ", _jsxs("span", { className: "muted small", children: ["@ ", rate(p.fee_rate)] })] }), _jsx("dt", { children: "Liq. price (approx.)" }), _jsx("dd", { "data-testid": "liq", children: price(p.liquidation_price_approx, tick) })] }), _jsx("ul", { className: "checks", "data-testid": "risk-checks", children: p.risk.checks.map((c) => (_jsxs("li", { className: c.ok ? "ok" : "fail", children: [c.ok ? "✓" : "✗", " ", c.check.replace(/_/g, " "), " ", c.detail && _jsx("span", { className: "muted small", children: c.detail })] }, c.check))) }), _jsx("p", { className: "muted small", children: p.note })] })] }));
}
function ReviewDialog({ body, preview: shown, estNotional, cfg, tick, onClose, }) {
    // costs for exactly this (frozen) order
    const [fresh, setFresh] = useState(null);
    useEffect(() => {
        let stale = false;
        post("/orders/preview", body, { noStepUp: true })
            .then((p) => !stale && setFresh(p))
            .catch(() => undefined);
        return () => {
            stale = true;
        };
    }, [body]);
    const preview = fresh ?? shown;
    // One key per review: a double click or a step-up retry can never place a second order.
    const [key] = useState(newKey);
    const positions = useQuery("/positions", {
        topics: ["positions"],
    });
    const current = num(positions.data?.find((p) => p.symbol === body.symbol)?.size) ?? 0;
    const effect = positionEffect(current, body.side, Number(body.size), Boolean(body.reduce_only));
    const large = needsSecondConfirm(num(preview?.notional) ?? estNotional, cfg.stepup_order_notional) && !body.reduce_only;
    const [step, setStep] = useState(1);
    const [result, setResult] = useState(null);
    const a = useAction();
    const place = () => a.run(async () => {
        const r = await post("/orders?wait_s=8", body, {
            idempotencyKey: key,
        });
        setResult(r);
        if (r.status === "done")
            toast("ok", `Order placed: ${String(body.side)} ${String(body.size)} ${String(body.symbol)}`);
        else if (r.status === "rejected")
            toast("error", `Rejected by Risk: ${r.reject_reason}`);
        else if (r.status === "failed")
            toast("error", `Exchange refused: ${r.error}`);
    });
    const side = String(body.side);
    return (_jsxs(Modal, { title: result
            ? "Order result"
            : step === 1
                ? "Review order"
                : "Confirm large order", onClose: onClose, children: [!result && (_jsxs(_Fragment, { children: [_jsxs("p", { className: "summary", children: [_jsx("b", { className: side === "buy" ? "pos" : "neg", children: side.toUpperCase() }), " ", String(body.size), " ", String(body.symbol), " ", String(body.kind).replace(/_/g, " "), body.limit_price
                                ? ` @ ${price(body.limit_price, tick)}`
                                : "", body.stop_price
                                ? ` trigger ${price(body.stop_price, tick)}`
                                : "", body.reduce_only ? " · reduce-only" : "", body.post_only ? " · post-only" : "", body.bracket_stop_loss_price
                                ? ` · SL ${String(body.bracket_stop_loss_price)}`
                                : "", body.bracket_take_profit_price
                                ? ` · TP ${String(body.bracket_take_profit_price)}`
                                : ""] }), preview && (_jsxs("p", { children: ["Notional ", _jsxs("b", { children: [fmt(preview.notional), " USD"] }), " \u00B7 margin \u2248", " ", fmt(preview.margin), " \u00B7 fee \u2248 ", fmt(preview.fee, 4), " \u00B7 liq \u2248", " ", price(preview.liquidation_price_approx, tick)] })), positions.data && (_jsxs("p", { className: effect.adds ? "warn" : "muted", "data-testid": "position-effect", role: effect.adds ? "alert" : undefined, children: [effect.adds ? "⚠ " : "", effect.text] })), preview && !preview.risk.approved && (_jsx(RiskFixes, { preview: preview, symbol: String(body.symbol), onChanged: onClose })), step === 2 && (_jsxs("p", { className: "warn", role: "alert", children: ["This order is above ", fmt(cfg.stepup_order_notional, 0), " USD notional. Confirm again to send it."] })), _jsxs("div", { className: "row", children: [large && step === 1 ? (_jsx("button", { className: `primary ${side}`, onClick: () => setStep(2), children: "Continue" })) : (_jsx("button", { className: `primary ${side}`, onClick: () => void place(), disabled: a.busy, children: a.busy ? "Sending…" : `Place ${side} order` })), _jsx("button", { onClick: onClose, disabled: a.busy, children: "Cancel" })] }), _jsx(ErrorText, { error: a.error })] })), result && (_jsxs(_Fragment, { children: [_jsxs("p", { "data-testid": "order-status", children: ["Status:", " ", _jsx(Badge, { kind: result.status === "done"
                                    ? "ok"
                                    : result.status === "rejected" || result.status === "failed"
                                        ? "critical"
                                        : "info", children: result.status }), result.replayed && (_jsx("span", { className: "muted small", children: " (already sent: same request)" }))] }), result.reject_reason && (_jsx("p", { className: "error", children: result.reject_reason })), result.error && _jsx("p", { className: "error", children: result.error }), !["done", "rejected", "failed"].includes(result.status) && (_jsx("p", { className: "muted", children: "Still in progress; it will appear under Orders when the exchange confirms it." })), _jsxs("div", { className: "row", children: [_jsx("button", { className: "primary", onClick: onClose, children: "Close" }), _jsx(Link, { to: "/orders", onClick: onClose, children: "Open orders \u2192" })] })] }))] }));
}
/** The latest stored order book snapshot (saved every ~10 s by the market data agent). */
function OrderBook({ symbol, mark, tick, onPick, }) {
    const q = useQuery(symbol ? `/market/book/${encodeURIComponent(symbol)}?depth=10` : null, { pollMs: 5000 });
    const b = q.data;
    if (!b || (!b.bids.length && !b.asks.length))
        return _jsx("p", { className: "muted small", children: "No order book snapshot stored yet." });
    const max = Math.max(1, ...[...b.bids, ...b.asks].map(([, s]) => Number(s)));
    const row = (side, [p, s], i) => (_jsxs("tr", { className: `book-${side} pick`, title: "Use this price as the limit price", onClick: () => onPick(String(Number(p))), children: [_jsx("td", { className: side === "bid" ? "pos" : "neg", children: price(p, tick) }), _jsxs("td", { className: "num", children: [_jsx("span", { className: "depth", style: { width: `${(Number(s) / max) * 100}%` } }), fmt(s, 0)] })] }, `${side}${i}`));
    return (_jsxs("div", { className: "order-book", "data-testid": "order-book", children: [_jsxs("table", { children: [_jsx("thead", { children: _jsxs("tr", { children: [_jsx("th", { children: "Price" }), _jsx("th", { className: "num", children: "Size" })] }) }), _jsxs("tbody", { children: [[...b.asks].reverse().map((l, i) => row("ask", l, i)), _jsx("tr", { className: "book-mid", children: _jsxs("td", { colSpan: 2, children: ["mark ", price(mark, tick), b.bids[0] && b.asks[0]
                                            ? ` · spread ${fmt(Number(b.asks[0][0]) - Number(b.bids[0][0]), 2)}`
                                            : ""] }) }), b.bids.map((l, i) => row("bid", l, i))] })] }), _jsxs("p", { className: "muted small", children: ["snapshot ", b.ts ? new Date(b.ts).toLocaleTimeString() : "", " \u00B7 click a price to use it as the limit"] })] }));
}
const TRADE_TABS = [
    ["positions", "Positions"],
    ["orders", "Open orders"],
    ["fills", "Fills"],
    ["history", "Order history"],
];
const NO_FILTER = {
    symbol: "",
    origin: "",
    from: "",
    to: "",
    state: "",
};
function TradeTabs() {
    const [tab, setTab] = useState("positions");
    return (_jsxs(_Fragment, { children: [_jsx(Tabs, { tabs: TRADE_TABS, value: tab, onChange: setTab }), tab === "positions" && _jsx(Positions, {}), tab === "orders" && _jsx(Orders, {}), tab === "fills" && (_jsx(Card, { title: "Fills", children: _jsx(FillsTable, { f: NO_FILTER }) })), tab === "history" && (_jsx(Card, { title: "Order history", children: _jsx(OrdersTable, { f: NO_FILTER }) }))] }));
}
