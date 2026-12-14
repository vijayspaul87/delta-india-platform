export const RSI_HIGH = 70;
export const RSI_LOW = 30;
export const RSI_COLORS = {
    ob: "#ff5f6d",
    os: "#2ec4a0",
    mid: "#9c8cf0",
};
export const rsiZone = (v) => v >= RSI_HIGH ? "ob" : v <= RSI_LOW ? "os" : "mid";
export function rsiState(v) {
    if (v === null || v === undefined || !Number.isFinite(v))
        return "";
    const z = rsiZone(v);
    return z === "ob"
        ? "overbought"
        : z === "os"
            ? "oversold"
            : v >= 50
                ? "above 50"
                : "below 50";
}
export class RsiZonesPrimitive {
    pts = [];
    chart = null;
    series = null;
    request = null;
    renderer = {
        draw: () => undefined,
        drawBackground: (t) => this.paint(t),
    };
    view = {
        zOrder: () => "bottom",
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
    setPoints(pts) {
        this.pts = pts;
        this.request?.();
    }
    paint(target) {
        const chart = this.chart;
        const series = this.series;
        if (!chart || !series)
            return;
        const ts = chart.timeScale();
        const yHi = series.priceToCoordinate(RSI_HIGH);
        const yLo = series.priceToCoordinate(RSI_LOW);
        if (yHi === null || yLo === null)
            return;
        target.useBitmapCoordinateSpace((scope) => {
            const ctx = scope.context;
            const hr = scope.horizontalPixelRatio;
            const vr = scope.verticalPixelRatio;
            // the 30-70 band
            ctx.fillStyle = "rgba(156, 140, 240, 0.08)";
            ctx.fillRect(0, Math.round(yHi * vr), scope.bitmapSize.width, Math.round((yLo - yHi) * vr));
            const xy = this.pts.flatMap((p) => {
                const x = ts.timeToCoordinate(p.time);
                return x === null ? [] : [{ x: x * hr, v: p.value }];
            });
            if (xy.length < 2)
                return;
            // area between the line and the level, only on its far side
            const fill = (level, clamp, color) => {
                const yl = series.priceToCoordinate(level);
                if (yl === null)
                    return;
                ctx.beginPath();
                ctx.moveTo(xy[0].x, yl * vr);
                for (const p of xy) {
                    const y = series.priceToCoordinate(clamp(p.v));
                    if (y !== null)
                        ctx.lineTo(p.x, y * vr);
                }
                ctx.lineTo(xy[xy.length - 1].x, yl * vr);
                ctx.closePath();
                ctx.fillStyle = color;
                ctx.fill();
            };
            fill(RSI_HIGH, (v) => Math.max(v, RSI_HIGH), "rgba(255, 95, 109, 0.28)");
            fill(RSI_LOW, (v) => Math.min(v, RSI_LOW), "rgba(46, 196, 160, 0.28)");
        });
    }
}
