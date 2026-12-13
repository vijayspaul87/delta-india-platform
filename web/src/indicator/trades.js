const WIN = "#2ec4a0";
const LOSS = "#ff5f6d";
const bucket = (iso, minutes) => {
    const s = Math.floor(new Date(iso).getTime() / 1000);
    const step = minutes * 60;
    return Math.floor(s / step) * step;
};
const n = (v) => v === null || v === undefined || v === "" ? null : Number(v);
/** Markers and connector segments for the trades, on bars of `minutes`. */
export function tradeOverlay(trades, minutes) {
    const markers = [];
    const segments = [];
    for (const t of trades) {
        const long = t.side === "long";
        const t0 = bucket(t.opened_at, minutes);
        const size = n(t.size) ?? 0;
        markers.push({
            time: t0,
            position: long ? "belowBar" : "aboveBar",
            shape: long ? "arrowUp" : "arrowDown",
            color: long ? WIN : LOSS,
            text: `${long ? "L" : "S"}${size}`,
        });
        if (t.status !== "closed" || !t.closed_at)
            continue;
        const net = n(t.net);
        const color = net !== null && net < 0 ? LOSS : WIN;
        const t1 = bucket(t.closed_at, minutes);
        markers.push({
            time: t1,
            position: long ? "aboveBar" : "belowBar",
            shape: "circle",
            color,
            size: 0.8,
            text: net === null ? "exit" : `${net >= 0 ? "+" : ""}${net.toFixed(2)}`,
        });
        const p1 = n(t.entry_price);
        const p2 = n(t.exit_price);
        if (p1 !== null && p2 !== null)
            segments.push({ from: t0, to: t1, p1, p2, color });
    }
    markers.sort((a, b) => a.time - b.time);
    return { markers, segments };
}
export class TradeLinesPrimitive {
    segments = [];
    chart = null;
    series = null;
    request = null;
    renderer = {
        draw: (t) => this.paint(t),
    };
    view = {
        zOrder: () => "normal",
        renderer: () => this.renderer,
    };
    attached(p) {
        this.chart = p.chart;
        this.series = p.series;
        this.request = p.requestUpdate;
    }
    detached() {
        this.chart = this.series = this.request = null;
    }
    paneViews() {
        return [this.view];
    }
    setSegments(s) {
        this.segments = s;
        this.request?.();
    }
    paint(target) {
        const chart = this.chart;
        const series = this.series;
        if (!chart || !series || this.segments.length === 0)
            return;
        const ts = chart.timeScale();
        target.useBitmapCoordinateSpace((scope) => {
            const ctx = scope.context;
            const hr = scope.horizontalPixelRatio;
            const vr = scope.verticalPixelRatio;
            ctx.lineWidth = Math.max(1, Math.round(1.5 * hr));
            ctx.setLineDash([4 * hr, 3 * hr]);
            for (const s of this.segments) {
                const x1 = ts.timeToCoordinate(s.from);
                const x2 = ts.timeToCoordinate(s.to);
                const y1 = series.priceToCoordinate(s.p1);
                const y2 = series.priceToCoordinate(s.p2);
                if (x1 === null || x2 === null || y1 === null || y2 === null)
                    continue;
                ctx.strokeStyle = s.color;
                ctx.globalAlpha = 0.85;
                ctx.beginPath();
                ctx.moveTo(x1 * hr, y1 * vr);
                ctx.lineTo(x2 * hr, y2 * vr);
                ctx.stroke();
            }
            ctx.setLineDash([]);
            ctx.globalAlpha = 1;
        });
    }
}
