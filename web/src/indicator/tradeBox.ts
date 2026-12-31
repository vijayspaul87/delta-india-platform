/** The running alert as a green and red box, from its candle to the right edge, behind the candles;
 * its entry, stop and target written on it (engine picture: common/alertchart.py). */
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
import { BOX_GREEN, BOX_RED, type BoxShape } from "../tradeBox";
import type { LabelSlots } from "./labels";

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class TradeBoxPrimitive implements ISeriesPrimitive<Time> {
  private shape: BoxShape | null = null;
  private words: "full" | "short" | "none" = "full";
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;

  constructor(private readonly slots: LabelSlots) {}

  private readonly views: IPrimitivePaneView[] = [
    { zOrder: () => "bottom", renderer: () => ({ draw: () => undefined, drawBackground: (t: Target) => this.fill(t) }) },
    { zOrder: () => "top", renderer: () => ({ draw: (t: Target) => this.write(t) }) },
  ];

  attached(p: SeriesAttachedParameter<Time>): void {
    this.chart = p.chart;
    this.series = p.series;
    this.request = p.requestUpdate;
  }

  detached(): void {
    this.chart = this.series = this.request = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }

  set(shape: BoxShape | null, words: "full" | "short" | "none"): void {
    this.shape = shape;
    this.words = words;
    this.request?.();
  }

  /** The box's left edge; a candle older than the loaded bars starts at the left of the chart. */
  private left(s: BoxShape, hr: number): number {
    const x = this.chart!.timeScale().timeToCoordinate(s.from as Time);
    return x === null ? 0 : Math.max(0, Math.round(x * hr));
  }

  private fill(target: Target): void {
    const { shape: s, series } = this;
    if (!s || !this.chart || !series) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
      const left = this.left(s, hr);
      if (left >= bitmapSize.width) return;
      const y = (p: number) => (series.priceToCoordinate(p) ?? 0) * vr;
      for (const z of s.zones) {
        const [t, b] = [Math.min(y(z.a), y(z.b)), Math.max(y(z.a), y(z.b))];
        ctx.fillStyle = z.good ? BOX_GREEN : BOX_RED;
        ctx.globalAlpha = 0.2;
        ctx.fillRect(left, t, bitmapSize.width - left, b - t);
      }
      ctx.globalAlpha = 1;
      for (const l of s.levels) {
        ctx.fillStyle = l.color;
        ctx.fillRect(left, Math.round(y(l.price)), bitmapSize.width - left, Math.max(1, Math.round(2 * vr)));
      }
    });
  }

  private write(target: Target): void {
    const { shape: s, series } = this;
    if (!s || !this.chart || !series) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
      const left = this.left(s, hr);
      const [W, H] = [bitmapSize.width, bitmapSize.height];
      if (left >= W) return;
      const tr = vr * textScale();
      if (s.run !== null) {
        // no target: an arrow out of the box
        const [x, y] = [Math.min(left + 24 * hr, W - 120 * hr), (series.priceToCoordinate(s.run) ?? 0) * vr];
        const tip = y - (s.up ? 1 : -1) * 34 * vr;
        const back = tip + (s.up ? 1 : -1) * 9 * vr;
        ctx.strokeStyle = BOX_GREEN;
        ctx.lineWidth = Math.round(3 * hr);
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x, tip);
        ctx.moveTo(x - 7 * hr, back);
        ctx.lineTo(x, tip);
        ctx.lineTo(x + 7 * hr, back);
        ctx.stroke();
      }
      if (this.words === "none") return;
      ctx.font = `bold ${Math.round(11 * tr)}px system-ui, sans-serif`;
      ctx.textBaseline = "middle";
      const h = 18 * tr;
      for (const l of s.levels) {
        const at0 = series.priceToCoordinate(l.price);
        if (at0 === null) continue;
        // a level above or below the prices in view: named at that edge, with an arrow to it
        const off = at0 * vr < 0 ? "↑ " : at0 * vr > H ? "↓ " : "";
        const y = off ? Math.min(Math.max(at0 * vr, h / 2 + 2 * vr), H - h / 2 - 2 * vr) : at0 * vr;
        const word = off + (this.words === "full" ? l.text : l.short);
        const w = ctx.measureText(word).width + 12 * hr;
        // on its line, clear of the price axis tags; taken: next to it, then above or under it
        const x0 = Math.max(4 * hr, W - w - (this.words === "full" ? 100 : 40) * hr);
        const x1 = Math.max(4 * hr, x0 - w - 8 * hr);
        const at = this.slots.place(
          [0, h, -h, 2 * h, -2 * h].flatMap((o): [number, number][] => [[x0, y - h / 2 + o], [x1, y - h / 2 + o]]),
          w, h, W, H,
        );
        if (!at) continue; // no room: the line stays, zooming in shows the words
        ctx.fillStyle = l.color;
        ctx.fillRect(at[0], at[1], w, h);
        ctx.fillStyle = "#ffffff";
        ctx.fillText(word, at[0] + 6 * hr, at[1] + h / 2 + vr);
      }
    });
  }
}
