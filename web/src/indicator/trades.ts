/** Journal trades on the chart: an entry arrow (L / S and the size), then a dashed line from
 * the entry price to the exit price with solid dots at both and the net result in a bold
 * label at the exit (green win, red loss). Readable at a glance, also on busy periods. */
import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  SeriesMarker,
  SeriesType,
  Time,
  UTCTimestamp,
} from "lightweight-charts";
import type { Dec } from "../api";
import { textScale } from "../textSize";

export interface ChartTrade {
  key: string;
  side: "long" | "short";
  status: "open" | "closed";
  size: Dec;
  entry_price: Dec;
  exit_price: Dec;
  opened_at: string;
  closed_at: string | null;
  net: Dec;
}

export interface Segment {
  from: number;
  to: number;
  p1: number;
  p2: number;
  color: string;
  /** the net result, shown bold at the exit */
  label: string;
}

const WIN = "#2ec4a0";
const LOSS = "#ff5f6d";
const bucket = (iso: string, minutes: number) => {
  const s = Math.floor(new Date(iso).getTime() / 1000);
  const step = minutes * 60;
  return Math.floor(s / step) * step;
};
const n = (v: Dec) =>
  v === null || v === undefined || v === "" ? null : Number(v);

/** Markers and connector segments for the trades, on bars of `minutes`. */
export function tradeOverlay(
  trades: ChartTrade[],
  minutes: number,
): { markers: SeriesMarker<Time>[]; segments: Segment[] } {
  const markers: SeriesMarker<Time>[] = [];
  const segments: Segment[] = [];
  for (const t of trades) {
    const long = t.side === "long";
    const t0 = bucket(t.opened_at, minutes);
    const size = n(t.size) ?? 0;
    markers.push({
      time: t0 as UTCTimestamp,
      position: long ? "belowBar" : "aboveBar",
      shape: long ? "arrowUp" : "arrowDown",
      color: long ? WIN : LOSS,
      text: `${long ? "L" : "S"}${size}`,
    });
    if (t.status !== "closed" || !t.closed_at) continue;
    const net = n(t.net);
    const color = net !== null && net < 0 ? LOSS : WIN;
    const t1 = bucket(t.closed_at, minutes);
    const label =
      net === null ? "exit" : `${net >= 0 ? "+" : ""}${net.toFixed(2)}`;
    const p1 = n(t.entry_price);
    const p2 = n(t.exit_price);
    if (p1 !== null && p2 !== null)
      segments.push({ from: t0, to: t1, p1, p2, color, label });
    // without prices, a marker on the exit bar instead
    else
      markers.push({
        time: t1 as UTCTimestamp,
        position: long ? "aboveBar" : "belowBar",
        shape: "circle",
        color,
        text: label,
      });
  }
  markers.sort((a, b) => (a.time as number) - (b.time as number));
  return { markers, segments };
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class TradeLinesPrimitive implements ISeriesPrimitive<Time> {
  private segments: Segment[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;
  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (t: Target) => this.paint(t),
  };
  private readonly view: IPrimitivePaneView = {
    zOrder: () => "normal",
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

  setSegments(s: Segment[]): void {
    this.segments = s;
    this.request?.();
  }

  private paint(target: Target): void {
    const chart = this.chart;
    const series = this.series;
    if (!chart || !series || this.segments.length === 0) return;
    const ts = chart.timeScale();
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      ctx.font = `bold ${Math.round(12 * vr * textScale())}px system-ui, sans-serif`;
      ctx.textBaseline = "middle";
      for (const s of this.segments) {
        const x1 = ts.timeToCoordinate(s.from as Time);
        const x2 = ts.timeToCoordinate(s.to as Time);
        const y1 = series.priceToCoordinate(s.p1);
        const y2 = series.priceToCoordinate(s.p2);
        if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
        const [ax, ay, bx, by] = [x1 * hr, y1 * vr, x2 * hr, y2 * vr];
        ctx.strokeStyle = s.color;
        ctx.fillStyle = s.color;
        ctx.lineWidth = Math.max(1, Math.round(2 * hr));
        ctx.setLineDash([5 * hr, 3 * hr]);
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.lineTo(bx, by);
        ctx.stroke();
        ctx.setLineDash([]);
        for (const [x, y] of [
          [ax, ay],
          [bx, by],
        ] as const) {
          ctx.beginPath();
          ctx.arc(x, y, 4 * hr, 0, Math.PI * 2);
          ctx.fill();
        }
        // the result in a pill right of the exit dot
        const w = ctx.measureText(s.label).width + 10 * hr;
        const h = 18 * vr * textScale();
        const lx = bx + 7 * hr;
        ctx.globalAlpha = 0.92;
        ctx.fillRect(lx, by - h / 2, w, h);
        ctx.globalAlpha = 1;
        ctx.fillStyle = "#ffffff";
        ctx.fillText(s.label, lx + 5 * hr, by + 1 * vr);
      }
    });
  }
}
