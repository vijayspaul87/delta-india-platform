/** RSI pane shading, TradingView style: a faint band between 30 and 70, red fill where the
 * RSI is above 70 (overbought) and green fill where it is below 30 (oversold). */
import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from "lightweight-charts";

export const RSI_HIGH = 70;
export const RSI_LOW = 30;
export const RSI_COLORS = {
  ob: "#ff5f6d",
  os: "#2ec4a0",
  mid: "#9c8cf0",
} as const;

export type RsiZone = "ob" | "os" | "mid";
export const rsiZone = (v: number): RsiZone =>
  v >= RSI_HIGH ? "ob" : v <= RSI_LOW ? "os" : "mid";

export function rsiState(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "";
  const z = rsiZone(v);
  return z === "ob"
    ? "overbought"
    : z === "os"
      ? "oversold"
      : v >= 50
        ? "above 50"
        : "below 50";
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];
export interface RsiPoint {
  time: number;
  value: number;
}

export class RsiZonesPrimitive implements ISeriesPrimitive<Time> {
  private pts: RsiPoint[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;
  private readonly renderer: IPrimitivePaneRenderer = {
    draw: () => undefined,
    drawBackground: (t: Target) => this.paint(t),
  };
  private readonly view: IPrimitivePaneView = {
    zOrder: () => "bottom",
    renderer: () => this.renderer,
  };

  attached(p: SeriesAttachedParameter<Time>): void {
    this.chart = p.chart;
    this.series = p.series;
    this.request = p.requestUpdate;
  }

  detached(): void {
    this.chart = this.series = this.request = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return [this.view];
  }

  setPoints(pts: RsiPoint[]): void {
    this.pts = pts;
    this.request?.();
  }

  private paint(target: Target): void {
    const chart = this.chart;
    const series = this.series;
    if (!chart || !series) return;
    const ts = chart.timeScale();
    const yHi = series.priceToCoordinate(RSI_HIGH);
    const yLo = series.priceToCoordinate(RSI_LOW);
    if (yHi === null || yLo === null) return;
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      // the 30-70 band
      ctx.fillStyle = "rgba(156, 140, 240, 0.08)";
      ctx.fillRect(
        0,
        Math.round(yHi * vr),
        scope.bitmapSize.width,
        Math.round((yLo - yHi) * vr),
      );
      const xy = this.pts.flatMap((p) => {
        const x = ts.timeToCoordinate(p.time as Time);
        return x === null ? [] : [{ x: x * hr, v: p.value }];
      });
      if (xy.length < 2) return;
      // area between the line and the level, only on its far side
      const fill = (
        level: number,
        clamp: (v: number) => number,
        color: string,
      ) => {
        const yl = series.priceToCoordinate(level);
        if (yl === null) return;
        ctx.beginPath();
        ctx.moveTo(xy[0]!.x, yl * vr);
        for (const p of xy) {
          const y = series.priceToCoordinate(clamp(p.v));
          if (y !== null) ctx.lineTo(p.x, y * vr);
        }
        ctx.lineTo(xy[xy.length - 1]!.x, yl * vr);
        ctx.closePath();
        ctx.fillStyle = color;
        ctx.fill();
      };
      fill(RSI_HIGH, (v) => Math.max(v, RSI_HIGH), "rgba(255, 95, 109, 0.28)");
      fill(RSI_LOW, (v) => Math.min(v, RSI_LOW), "rgba(46, 196, 160, 0.28)");
    });
  }
}
