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
import { bucketStart } from "../chartTime";
import { textScale } from "../textSize";
import { LabelSlots } from "./labels";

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
  /** the net result, shown bold at the exit; "" = counted in another label on that candle */
  label: string;
  /** the label's own colour, when it sums trades that did not all end the same way */
  labelColor?: string;
}

const WIN = "#2ec4a0";
const LOSS = "#ff5f6d";
/** The chart candle a moment falls in: counted from midnight UTC like the candles (a 7m candle is
 * not on the epoch grid, and a line to a candle that does not exist is not drawn). */
const candle = (iso: string, minutes: number) =>
  bucketStart(Math.floor(new Date(iso).getTime() / 1000), minutes);
const money = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
const n = (v: Dec) =>
  v === null || v === undefined || v === "" ? null : Number(v);

/** Markers and connector segments for the trades, on bars of `minutes`. Trades booked on a low
 * timeframe stay readable on a higher one: several that began and ended inside one candle are one
 * mark ("3 trades +12.40"), entries on one candle are one arrow, and results on one candle are one
 * sum. */
export function tradeOverlay(
  trades: ChartTrade[],
  minutes: number,
): { markers: SeriesMarker<Time>[]; segments: Segment[] } {
  const markers: SeriesMarker<Time>[] = [];
  const segments: Segment[] = [];
  const all = trades.map((t) => ({
    t,
    t0: candle(t.opened_at, minutes),
    t1: t.status === "closed" && t.closed_at ? candle(t.closed_at, minutes) : null,
  }));
  const inside = new Map<number, ChartTrade[]>();
  for (const { t, t0, t1 } of all)
    if (t0 === t1) inside.set(t0, [...(inside.get(t0) ?? []), t]);
  for (const [time, ts] of inside) {
    if (ts.length < 2) continue;
    const net = ts.reduce((s, t) => s + (n(t.net) ?? 0), 0);
    markers.push({
      time: time as UTCTimestamp,
      position: "belowBar",
      shape: "circle",
      color: net < 0 ? LOSS : WIN,
      text: `${ts.length} trades ${money(net)}`,
    });
  }
  const entries = new Map<string, { time: number; long: boolean; size: number; count: number }>();
  const exits = new Map<number, { seg: Segment; net: number; count: number }>();
  for (const { t, t0, t1 } of all) {
    if (t0 === t1 && inside.get(t0)!.length > 1) continue;
    const long = t.side === "long";
    const key = `${t0}|${t.side}`;
    const e = entries.get(key) ?? { time: t0, long, size: 0, count: 0 };
    e.size += n(t.size) ?? 0;
    e.count += 1;
    entries.set(key, e);
    if (t1 === null) continue;
    const net = n(t.net);
    const color = net !== null && net < 0 ? LOSS : WIN;
    const label = net === null ? "exit" : money(net);
    const p1 = n(t.entry_price);
    const p2 = n(t.exit_price);
    if (p1 !== null && p2 !== null) {
      const seg: Segment = { from: t0, to: t1, p1, p2, color, label };
      segments.push(seg);
      const x = exits.get(t1);
      if (!x) exits.set(t1, { seg, net: net ?? 0, count: 1 });
      else {
        x.net += net ?? 0;
        x.count += 1;
        x.seg.label = `${x.count} trades ${money(x.net)}`;
        x.seg.labelColor = x.net < 0 ? LOSS : WIN;
        seg.label = "";
      }
    }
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
  for (const e of entries.values())
    markers.push({
      time: e.time as UTCTimestamp,
      position: e.long ? "belowBar" : "aboveBar",
      shape: e.long ? "arrowUp" : "arrowDown",
      color: e.long ? WIN : LOSS,
      text: `${e.long ? "L" : "S"}${e.size}${e.count > 1 ? ` (${e.count} trades)` : ""}`,
    });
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
      const slots = new LabelSlots();
      const size = scope.bitmapSize;
      // newest first: where two results do not fit, the newer one keeps its place
      for (const s of [...this.segments].sort((a, b) => b.to - a.to)) {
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
        if (!s.label) continue;
        // the result in a pill right of the exit dot
        const w = ctx.measureText(s.label).width + 10 * hr;
        const h = 18 * vr * textScale();
        // right of the exit; taken: under or over it; no room: the dot stays, zooming in shows it
        const right = bx + 7 * hr;
        const at = slots.place(
          [0, 1.1, -1.1, 2.2, -2.2].map((k): [number, number] => [right, by - h / 2 + k * h]),
          w, h, size.width, size.height,
        );
        if (!at) continue;
        const [lx, ly] = at;
        ctx.fillStyle = s.labelColor ?? s.color;
        ctx.globalAlpha = 0.92;
        ctx.fillRect(lx, ly, w, h);
        ctx.globalAlpha = 1;
        ctx.fillStyle = "#ffffff";
        ctx.fillText(s.label, lx + 5 * hr, ly + h / 2 + 1 * vr);
      }
    });
  }
}
