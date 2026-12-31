/** Filled order-block bands on the chart (like the Pine script's boxes): a Lightweight Charts
 * series primitive that paints a rectangle from each zone's candle to the right edge,
 * behind the candles. */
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
import { textScale } from "../textSize";
import type { LabelSlots } from "./labels";

export interface Band {
  from: number; // epoch seconds of the zone's candle
  top: number;
  btm: number;
  fill: string;
  line: string;
  /** what the zone is, written on it near the price axis */
  label?: string;
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class BandsPrimitive implements ISeriesPrimitive<Time> {
  constructor(private readonly slots: LabelSlots) {}

  private bands: Band[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: () => undefined,
    drawBackground: (target: Target) => this.paint(target),
  };
  private readonly view: IPrimitivePaneView = { zOrder: () => "bottom", renderer: () => this.renderer };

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

  setBands(bands: Band[]): void {
    this.bands = bands;
    this.request?.();
  }

  private paint(target: Target): void {
    const chart = this.chart;
    const series = this.series;
    if (!chart || !series) return;
    const ts = chart.timeScale();
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      const right = scope.bitmapSize.width;
      const k = this.slots.corner() ?? [0, 0, 340, 72]; // the trend box in the corner
      this.slots.begin([k[0] * hr, k[1] * vr, k[2] * hr, k[3] * vr]);
      const named: [string, number, number][] = [];
      for (const b of this.bands) {
        const x = ts.timeToCoordinate(b.from as Time);
        const y1 = series.priceToCoordinate(b.top);
        const y2 = series.priceToCoordinate(b.btm);
        if (y1 === null || y2 === null) continue;
        // a zone older than the loaded bars starts at the left edge
        const left = x === null ? 0 : Math.max(0, Math.round(x * hr));
        const top = Math.round(Math.min(y1, y2) * vr);
        const height = Math.max(1, Math.round(Math.abs(y2 - y1) * vr));
        ctx.fillStyle = b.fill;
        ctx.fillRect(left, top, right - left, height);
        ctx.fillStyle = b.line;
        ctx.fillRect(left, top, right - left, Math.max(1, Math.round(vr)));
        ctx.fillRect(left, top + height - Math.max(1, Math.round(vr)), right - left, Math.max(1, Math.round(vr)));
        if (b.label) {
          const tr = vr * textScale();
          ctx.font = `bold ${Math.round(10 * tr)}px system-ui, sans-serif`;
          const w = ctx.measureText(b.label).width;
          const lx = Math.max(left + 4 * hr, right - w - 100 * hr); // clear of the EMA tags
          const h = 12 * tr;
          const base = Math.min(height - 2 * vr, 11 * tr);
          // two zones of a kind over each other: the name once
          if (named.some((n) => n[0] === b.label && Math.abs(n[1] - lx) < w && Math.abs(n[2] - top) < 2 * h)) continue;
          named.push([b.label, lx, top]);
          const xs = [lx, lx - w - 12 * hr, lx - 2 * (w + 12 * hr)].filter((v) => v >= left);
          const at = this.slots.place(
            xs.map((v) => [v, top + base - 10 * tr]),
            w,
            h,
            right,
            scope.bitmapSize.height,
          );
          ctx.fillStyle = b.line;
          if (at) ctx.fillText(b.label, at[0], at[1] + 10 * tr);
        }
      }
    });
  }
}

/** A broken zone flips: broken demand acts as supply, broken supply as demand. */
export const ZONE_LABEL = {
  bull: "Demand zone",
  bullBreak: "Broken demand → now supply",
  bear: "Supply zone",
  bearBreak: "Broken supply → now demand",
} as const;

const COLORS = {
  bull: [33, 87, 243], // #2157f3 bullish OB (demand)
  bullBreak: [255, 17, 0], // #ff1100 bullish OB broken
  bear: [255, 93, 0], // #ff5d00 bearish OB (supply)
  bearBreak: [12, 181, 26], // #0cb51a bearish OB broken
} as const;

/** Band colours as the Pine script draws them (80% transparent fill, solid edge). */
export function bandFor(z: { side: "bull" | "bear"; breaker: boolean; loc: number; top: number; btm: number }): Band {
  const [r, g, b] = COLORS[`${z.side}${z.breaker ? "Break" : ""}` as keyof typeof COLORS];
  return {
    from: z.loc,
    top: z.top,
    btm: z.btm,
    fill: `rgba(${r}, ${g}, ${b}, 0.22)`,
    line: `rgba(${r}, ${g}, ${b}, 0.85)`,
    label: ZONE_LABEL[`${z.side}${z.breaker ? "Break" : ""}` as keyof typeof ZONE_LABEL],
  };
}
