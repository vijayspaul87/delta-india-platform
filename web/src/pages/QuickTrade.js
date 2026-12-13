import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useEffect, useMemo, useRef, useState } from "react";
import { del, patch, post } from "../api";
import { leverageChoices, RiskFixes } from "../components/RiskFixes";
import { Badge, ErrorText, toast } from "../components/ui";
import { roundToTick, unrealizedPnl } from "../calc";
import { fmt, num, price, signed } from "../format";
import { useAction, useDebounced, useMark, useQuery } from "../hooks";
import { navigate } from "../router";
/** Phones: is the screen narrow (follows rotation / resizing)? */
export function useIsPhone(maxWidth = 800) {
    const q = `(max-width: ${maxWidth}px)`;
    const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
    useEffect(() => {
        const mq = window.matchMedia(q);
        const on = () => setM(mq.matches);
        mq.addEventListener("change", on);
        return () => mq.removeEventListener("change", on);
    }, [q]);
    return m;
}
/** Prices and USD for an order: linear contracts, PnL = lots x contract value x points.
 *  Fees: entry at the maker (limit) or taker (market) rate, take-profit maker, stop taker. */
export function sheetCalc(side, entry, size, slPts, tpPts, cv, maker, taker, market) {
    const d = side === "buy" ? 1 : -1;
    const sl = entry - d * slPts;
    const tp = entry + d * tpPts;
    const q = size * cv; // coins
    const feeIn = q * entry * (market ? taker : maker);
    const feeTp = q * tp * maker;
    const feeSl = q * sl * taker;
    const riskUsd = slPts * q;
    const rewardUsd = tpPts * q;
    return {
        entry,
        sl,
        tp,
        riskUsd,
        rewardUsd,
        feesUsd: feeIn + feeSl,
        rrAfterFees: riskUsd > 0 ? (rewardUsd - feeIn - feeTp) / (riskUsd + feeIn + feeSl) : 0,
        perPointUsd: q,
    };
}
function Sparkline({ candles }) {
    const pts = (candles ?? []).map((c) => Number(c.close)).filter(Number.isFinite);
    if (pts.length < 2)
        return _jsx("div", { className: "qt-spark empty" });
    const lo = Math.min(...pts);
    const hi = Math.max(...pts);
    const w = 300;
    const h = 64;
    const xy = pts.map((p, i) => `${((i / (pts.length - 1)) * w).toFixed(1)},${(h - ((p - lo) / (hi - lo || 1)) * h).toFixed(1)}`);
    const up = (pts.at(-1) ?? 0) >= (pts[0] ?? 0);
    return (_jsx("svg", { className: `qt-spark ${up ? "up" : "down"}`, viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none", "aria-hidden": "true", children: _jsx("polyline", { points: xy.join(" "), fill: "none", strokeWidth: "2" }) }));
}
/** Press and hold ~0.9 s to confirm (no accidental taps). */
function HoldButton({ label, side, disabled, onConfirm }) {
    const [p, setP] = useState(0);
    const timer = useRef(null);
    const stop = () => {
        if (timer.current)
            clearInterval(timer.current);
        timer.current = null;
        setP(0);
    };
    const start = () => {
        if (disabled || timer.current)
            return;
        const t0 = Date.now();
        timer.current = setInterval(() => {
            const v = Math.min(1, (Date.now() - t0) / 900);
            setP(v);
            if (v >= 1) {
                stop();
                if (navigator.vibrate)
                    navigator.vibrate(30);
                onConfirm();
            }
        }, 30);
    };
    useEffect(() => stop, []);
    return (_jsxs("button", { type: "button", className: `qt-hold ${side}`, disabled: disabled, onPointerDown: start, onPointerUp: stop, onPointerLeave: stop, onPointerCancel: stop, onKeyDown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onConfirm(); // keyboard users: Enter confirms
            }
        }, onContextMenu: (e) => e.preventDefault(), children: [_jsx("span", { className: "qt-hold-fill", style: { width: `${p * 100}%` } }), _jsx("span", { className: "qt-hold-label", children: p > 0 ? "Keep holding…" : label })] }));
}
function Stepper({ label, value, onChange, step, suffix }) {
    const n = Number(value) || 0;
    const dec = (x) => String(Math.max(0, Math.round((x + Number.EPSILON) * 1e8) / 1e8));
    return (_jsxs("label", { className: "qt-step", children: [_jsx("span", { className: "muted small", children: label }), _jsxs("span", { className: "qt-step-row", children: [_jsx("button", { type: "button", "aria-label": `${label} minus`, onClick: () => onChange(dec(n - step)), children: "\u2212" }), _jsx("input", { inputMode: "decimal", "aria-label": label, value: value, onChange: (e) => onChange(e.target.value) }), _jsx("button", { type: "button", "aria-label": `${label} plus`, onClick: () => onChange(dec(n + step)), children: "+" })] }), suffix && _jsx("span", { className: "muted small", children: suffix })] }));
}
function LeveragePicker({ sym, current, productMax, riskMax, onChanged, }) {
    const a = useAction();
    const choices = leverageChoices(productMax, riskMax);
    const over = current !== null && riskMax !== null && current > riskMax;
    const set = (x) => a.run(async () => {
        const r = await post("/leverage?wait_s=8", { symbol: sym, leverage: String(x) });
        toast(r.status === "done" ? "ok" : "error", `Leverage ${x}x: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}`);
        onChanged();
    });
    return (_jsxs("div", { className: "qt-lev", children: [_jsxs("span", { className: `small ${over ? "neg" : "muted"}`, children: ["Leverage ", current === null ? "—" : `${fmt(current, 0)}x`, riskMax !== null ? ` · your limit ${fmt(riskMax, 0)}x` : ""] }), _jsx("div", { className: "qt-lev-row", role: "group", "aria-label": "Leverage", children: choices.map((x) => (_jsxs("button", { type: "button", className: current === x ? "on" : "", disabled: a.busy, onClick: () => void set(x), children: [x, "x"] }, x))) })] }));
}
function OrderSheet({ side: side0, sym, product, quote, mark, defaultSize, slDefault, tpDefault, onClose, onLeverage, }) {
    const tick = product?.tick_size;
    const tickN = num(tick) ?? 0.5;
    const [side, setSide] = useState(side0);
    const [kind, setKind] = useState("market");
    const passive = side === "buy" ? quote?.best_bid : quote?.best_ask;
    const [limit, setLimit] = useState(() => String(num(passive) ?? mark ?? ""));
    const [size, setSize] = useState(String(defaultSize));
    const [slPts, setSlPts] = useState(roundToTick(slDefault, tick));
    const [tpPts, setTpPts] = useState(roundToTick(tpDefault, tick));
    const [result, setResult] = useState(null);
    const a = useAction();
    const cv = num(product?.contract_value) ?? 1;
    const entry = kind === "market" ? mark : num(limit);
    const sizeN = Math.max(0, Math.floor(Number(size) || 0));
    const c = entry && sizeN > 0 && Number(slPts) > 0 && Number(tpPts) > 0
        ? sheetCalc(side, entry, sizeN, Number(slPts), Number(tpPts), cv, num(product?.maker_commission_rate) ?? 0.0002, num(product?.taker_commission_rate) ?? 0.0005, kind === "market")
        : null;
    const body = c
        ? {
            symbol: sym,
            side,
            size: sizeN,
            kind,
            ...(kind === "limit" ? { limit_price: roundToTick(c.entry, tick) } : {}),
            bracket_stop_loss_price: roundToTick(c.sl, tick),
            bracket_take_profit_price: roundToTick(c.tp, tick),
        }
        : null;
    const key = useDebounced(body ? JSON.stringify(body) : null, 400);
    const [recheck, setRecheck] = useState(0);
    const [pv, setPv] = useState(null);
    useEffect(() => {
        if (!key)
            return;
        let live = true;
        post("/orders/preview", JSON.parse(key), { noStepUp: true })
            .then((p) => live && setPv({ key, p, err: null }))
            .catch((e) => live && setPv({ key, p: null, err: e instanceof Error ? e.message : String(e) }));
        return () => {
            live = false;
        };
    }, [key, recheck]);
    const preview = pv && pv.key === key ? pv.p : null;
    const place = () => a.run(async () => {
        if (!body)
            return;
        setResult("Sending…");
        const r = await post("/orders?wait_s=6", body);
        const msg = r.status === "done"
            ? "Placed ✓"
            : r.status === "rejected"
                ? `Refused by Risk: ${r.reject_reason ?? ""}`
                : r.status === "failed"
                    ? `Exchange refused: ${r.error ?? ""}`
                    : `Status: ${r.status}`;
        setResult(msg);
        toast(r.status === "done" ? "ok" : "error", `${side === "buy" ? "LONG" : "SHORT"} ${sizeN} ${sym}: ${msg}`);
        if (r.status === "done")
            setTimeout(onClose, 900);
    });
    const long = side === "buy";
    return (_jsx("div", { className: "qt-sheet-wrap", onMouseDown: (e) => e.target === e.currentTarget && onClose(), children: _jsxs("div", { className: "qt-sheet", role: "dialog", "aria-label": "New order", children: [_jsx("div", { className: "qt-grab" }), _jsxs("div", { className: "qt-seg", children: [_jsx("button", { type: "button", className: long ? "on buy" : "", onClick: () => setSide("buy"), children: "LONG" }), _jsx("button", { type: "button", className: !long ? "on sell" : "", onClick: () => setSide("sell"), children: "SHORT" })] }), _jsxs("div", { className: "qt-seg small", children: [_jsx("button", { type: "button", className: kind === "market" ? "on" : "", onClick: () => setKind("market"), children: "Market" }), _jsx("button", { type: "button", className: kind === "limit" ? "on" : "", onClick: () => {
                                setKind("limit");
                                if (!limit)
                                    setLimit(String(num(passive) ?? mark ?? ""));
                            }, children: "Limit" })] }), kind === "limit" && (_jsx(Stepper, { label: "Limit price", value: limit, onChange: setLimit, step: tickN, suffix: `best ${long ? "bid" : "ask"} ${price(passive, tick)}` })), _jsx(Stepper, { label: "Size (lots)", value: size, onChange: setSize, step: Math.max(1, Math.round(defaultSize / 10) || 1), suffix: c ? `= $${fmt(c.perPointUsd, 3)} per point` : undefined }), _jsx(LeveragePicker, { sym: sym, current: num(preview?.leverage ?? quote?.leverage), productMax: num(product?.max_leverage), riskMax: num(quote?.risk_max_leverage), onChanged: () => {
                        onLeverage();
                        setRecheck((n) => n + 1);
                    } }), _jsxs("div", { className: "qt-two", children: [_jsx(Stepper, { label: "Stop-loss (points)", value: slPts, onChange: setSlPts, step: tickN * 10, suffix: c ? `${price(c.sl, tick)} · −$${fmt(c.riskUsd)}` : undefined }), _jsx(Stepper, { label: "Take-profit (points)", value: tpPts, onChange: setTpPts, step: tickN * 10, suffix: c ? `${price(c.tp, tick)} · +$${fmt(c.rewardUsd)}` : undefined })] }), _jsxs("dl", { className: "qt-sum", children: [_jsx("dt", { children: "Entry" }), _jsx("dd", { children: kind === "market" ? `market ≈ ${price(entry, tick)}` : price(entry, tick) }), _jsx("dt", { children: "Risk / reward" }), _jsxs("dd", { children: [_jsxs("span", { className: "neg", children: ["\u2212$", fmt(c?.riskUsd)] }), " / ", _jsxs("span", { className: "pos", children: ["+$", fmt(c?.rewardUsd)] })] }), _jsx("dt", { children: "R:R after fees" }), _jsxs("dd", { className: c && c.rrAfterFees < 1 ? "neg" : "", children: ["1 : ", fmt(c?.rrAfterFees)] }), _jsx("dt", { children: "Margin \u00B7 leverage" }), _jsxs("dd", { children: ["$", fmt(preview?.margin), " \u00B7 ", fmt(preview?.leverage ?? quote?.leverage, 0), "x"] }), _jsx("dt", { children: "Liquidation \u2248" }), _jsx("dd", { children: price(preview?.liquidation_price_approx, tick) })] }), _jsxs("div", { className: "qt-sheet-foot", children: [_jsx(RiskFixes, { preview: preview, quote: quote, symbol: sym, size: sizeN, onSize: (n) => setSize(String(n)), onChanged: () => {
                                onLeverage();
                                setRecheck((n) => n + 1);
                            } }), preview?.step_up_required && !preview.stepped_up && _jsx("p", { className: "muted small", children: "Large order: you will be asked for your code." }), _jsx(ErrorText, { error: a.error ?? (pv && pv.key === key ? pv.err : null) }), result && _jsx("p", { className: "qt-result", children: result }), _jsx(HoldButton, { side: side, disabled: !body || a.busy || (preview !== null && !preview.risk.approved), label: `Hold to ${long ? "LONG" : "SHORT"} ${sizeN} ${sym}`, onConfirm: () => void place() }), _jsx("button", { type: "button", className: "qt-cancel", onClick: onClose, children: "Cancel" })] })] }) }));
}
/** Phone trade screen: price, your position, open orders, LONG / SHORT with an order sheet. */
export function QuickTrade({ cfg, symbol, onAdvanced }) {
    const sym = symbol ?? cfg.symbols[0] ?? "";
    const products = useQuery("/market/products");
    const product = products.data?.find((p) => p.symbol === sym);
    const quote = useQuery(sym ? `/market/quote/${encodeURIComponent(sym)}` : null, { pollMs: 5000 });
    const live = useMark(sym);
    const mark = live ?? num(quote.data?.mark_price) ?? null;
    const candles = useQuery(sym ? `/market/candles?symbol=${encodeURIComponent(sym)}&resolution=1m&limit=180` : null, { pollMs: 60_000 });
    const positions = useQuery("/positions", { topics: ["positions"], pollMs: 15_000 });
    const orders = useQuery("/orders/open", { topics: ["orders"], pollMs: 15_000 });
    const limits = useQuery(sym ? `/risk-limits?symbol=${encodeURIComponent(sym)}` : null);
    const presets = useQuery("/bracket-presets");
    const bot = useQuery("/bot?limit=1", { pollMs: 30_000 });
    const [sheet, setSheet] = useState(null);
    const a = useAction();
    const tick = product?.tick_size;
    const pos = positions.data?.find((p) => p.symbol === sym && Number(p.size) !== 0);
    const mine = (orders.data ?? []).filter((o) => o.symbol === sym);
    const slOrder = mine.find((o) => o.stop_order_type === "stop_loss_order");
    const tpOrder = mine.find((o) => o.stop_order_type === "take_profit_order");
    const others = mine.filter((o) => o !== slOrder && o !== tpOrder);
    const preset = presets.data?.presets.find((p) => p.symbol === sym);
    const stopPct = num(limits.data?.default_stop_pct) ?? 0.5;
    const rr = num(limits.data?.reward_risk) ?? 2;
    const slDefault = num(preset?.stop_points) ?? ((mark ?? 0) * stopPct) / 100;
    const tpDefault = num(preset?.target_points) ?? slDefault * rr;
    const defaultSize = Math.max(1, Math.floor(Number(limits.data?.default_order_size) || 0) || 1);
    const cv = num(product?.contract_value) ?? 1;
    const upnl = pos ? unrealizedPnl(pos.size, pos.entry_price, mark ?? pos.mark_price, product) : null;
    const marginN = num(pos?.margin);
    const long = pos ? Number(pos.size) > 0 : true;
    const pts = (p) => {
        const e = num(pos?.entry_price);
        const v = num(p);
        return e !== null && v !== null ? Math.abs(v - e) : null;
    };
    const usd = (points) => (points === null || !pos ? null : points * Math.abs(Number(pos.size)) * cv);
    const close = (percent) => a.run(async () => {
        const r = await post(`/positions/${encodeURIComponent(sym)}/close?wait_s=6`, { percent });
        toast(r.status === "done" ? "ok" : "error", `Close ${percent}% ${sym}: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}`);
    });
    const breakeven = () => a.run(async () => {
        if (!slOrder || !pos)
            return;
        const r = await patch(`/orders/${slOrder.id}`, { symbol: sym, stop_price: roundToTick(Number(pos.entry_price), tick) });
        toast(r.status === "done" ? "ok" : "error", `Stop-loss to breakeven: ${r.status}${r.reject_reason ? ` (${r.reject_reason})` : ""}`);
    });
    const cancel = (o) => a.run(async () => {
        const r = await del(`/orders/${o.id}?symbol=${encodeURIComponent(sym)}`);
        toast(r.status === "done" ? "ok" : "error", `Cancel order ${o.id}: ${r.status}`);
    });
    const chg = num(quote.data?.change_24h_pct);
    const sparkCandles = useMemo(() => candles.data, [candles.data]);
    return (_jsxs("div", { className: "qt", children: [_jsxs("div", { className: "qt-pills", role: "tablist", "aria-label": "Symbol", children: [cfg.symbols.map((s) => (_jsx("button", { type: "button", role: "tab", "aria-selected": s === sym, className: s === sym ? "on" : "", onClick: () => navigate(`/trade/${s}`), children: s.replace(/USD$/, "") }, s))), _jsx("button", { type: "button", className: "qt-adv", onClick: onAdvanced, children: "Advanced" })] }), _jsxs("div", { className: "qt-price", children: [_jsxs("div", { children: [_jsx("div", { className: "qt-big", "data-testid": "mark", children: price(mark, tick) }), _jsxs("div", { className: `small ${chg === null ? "muted" : chg >= 0 ? "pos" : "neg"}`, children: [chg === null ? "—" : `${signed(chg)} %`, " 24h \u00B7 bid ", price(quote.data?.best_bid, tick), " \u00B7 ask ", price(quote.data?.best_ask, tick)] })] }), _jsx("button", { type: "button", className: "qt-chart-btn", onClick: onAdvanced, "aria-label": "Open the full chart", children: _jsx(Sparkline, { candles: sparkCandles }) })] }), _jsx(ErrorText, { error: quote.error ?? a.error }), _jsxs("section", { className: "qt-card", "aria-label": "Position", children: [_jsx("h3", { children: "Position" }), pos ? (_jsxs(_Fragment, { children: [_jsxs("div", { className: "qt-pos-head", children: [bot.data?.open.some((t) => t.mode === "live" && t.symbol === sym) && _jsx(Badge, { kind: "critical", children: "\uD83E\uDD16 BOT" }), _jsx(Badge, { kind: long ? "ok" : "critical", children: long ? "LONG" : "SHORT" }), " ", _jsx("b", { children: fmt(Math.abs(Number(pos.size)), 0) }), " lots @ ", price(pos.entry_price, tick), _jsxs("span", { className: `qt-pnl ${upnl !== null && upnl >= 0 ? "pos" : "neg"}`, children: [upnl === null ? "—" : `${upnl >= 0 ? "+" : "−"}$${fmt(Math.abs(upnl))}`, upnl !== null && marginN ? _jsxs("small", { children: [" (", signed((upnl / marginN) * 100, 1), "%)"] }) : null] })] }), _jsxs("div", { className: "qt-legs", children: [_jsxs("div", { children: [_jsx("span", { className: "muted small", children: "Stop-loss" }), _jsx("b", { children: slOrder ? price(slOrder.stop_price, tick) : _jsx("span", { className: "warn", children: "none" }) }), slOrder && _jsxs("span", { className: "small neg", children: [fmt(pts(slOrder.stop_price), 1), " pts \u00B7 \u2212$", fmt(usd(pts(slOrder.stop_price)))] })] }), _jsxs("div", { children: [_jsx("span", { className: "muted small", children: "Take-profit" }), _jsx("b", { children: tpOrder ? price(tpOrder.stop_price, tick) : _jsx("span", { className: "warn", children: "none" }) }), tpOrder && _jsxs("span", { className: "small pos", children: [fmt(pts(tpOrder.stop_price), 1), " pts \u00B7 +$", fmt(usd(pts(tpOrder.stop_price)))] })] }), _jsxs("div", { children: [_jsx("span", { className: "muted small", children: "Liquidation" }), _jsx("b", { children: price(pos.liquidation_price, tick) })] })] }), _jsxs("div", { className: "qt-actions", children: [_jsx("button", { type: "button", onClick: () => void close(50), disabled: a.busy, children: "Close 50%" }), _jsx("button", { type: "button", className: "danger", onClick: () => void close(100), disabled: a.busy, children: "Close" }), _jsx("button", { type: "button", onClick: () => void breakeven(), disabled: a.busy || !slOrder, children: "SL \u2192 breakeven" })] })] })) : (_jsxs("p", { className: "muted", children: ["No ", sym, " position."] }))] }), _jsxs("section", { className: "qt-card", "aria-label": "Open orders", children: [_jsxs("h3", { children: ["Open orders ", others.length ? `(${others.length})` : ""] }), others.length ? (_jsx("ul", { className: "qt-orders", children: others.map((o) => (_jsxs("li", { children: [_jsx("span", { className: o.side === "buy" ? "pos" : "neg", children: o.side === "buy" ? "BUY" : "SELL" }), " ", fmt(o.unfilled_size, 0), " @", " ", price(o.limit_price ?? o.stop_price, tick), _jsxs("span", { className: "muted small", children: [" ", o.order_type.replace("_order", "")] }), _jsx("button", { type: "button", className: "small", onClick: () => void cancel(o), disabled: a.busy, children: "Cancel" })] }, o.id))) })) : (_jsx("p", { className: "muted", children: "None." }))] }), _jsxs("div", { className: "qt-bar", children: [_jsx("button", { type: "button", className: "buy", onClick: () => setSheet("buy"), disabled: !mark, children: "LONG" }), _jsx("button", { type: "button", className: "sell", onClick: () => setSheet("sell"), disabled: !mark, children: "SHORT" })] }), sheet && (_jsx(OrderSheet, { side: sheet, sym: sym, product: product, quote: quote.data, mark: mark, defaultSize: defaultSize, slDefault: slDefault, tpDefault: tpDefault, onClose: () => setSheet(null), onLeverage: () => quote.reload() }))] }));
}
