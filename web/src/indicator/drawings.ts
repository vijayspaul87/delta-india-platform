/** Chart drawings: trend lines, horizontal lines and boxes, anchored to (time, price) so they
 * stay put across timeframes. Saved per symbol in this browser. */
import type {
  IChartApi,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from "lightweight-charts";
import { textScale } from "../textSize";
import type { LabelSlots } from "./labels";
import {
  computeProfile,
  brokenSwings,
  swingChain,
  swingLeg,
  type OHLCV,
  type Profile,
} from "./frvp";

export type Tool = "cursor" | "trend" | "hline" | "box" | "frvp";
export interface Anchor {
  t: number; // epoch seconds (may fall between bars)
  p: number; // price
}
export interface Drawing {
  id: string;
  kind: Exclude<Tool, "cursor">;
  a: Anchor;
  b?: Anchor; // second point (trend, box)
  color: string;
  /** FRVP that follows the market: "pdh-tdl" (the saved name, kept so existing drawings
   * carry on) = the last big swing, found automatically (frvp.ts swingLeg) */
  auto?: "pdh-tdl";
  /** a dashed line (the automatic 30m trend lines) */
  dashed?: boolean;
  /** a trend line that carries on past its second point to the price axis */
  ray?: boolean;
  /** a label by the line near the price axis */
  label?: string;
}

export const DRAW_COLORS = [
  "#5b8cff",
  "#e8b84a",
  "#2ec4a0",
  "#ff5f6d",
  "#c792ea",
];

// ---------------------------------------------------------------- time <-> bar index

/** Fractional bar index of a time, given the bar start times (ascending) and bar length;
 * extrapolates past either end at one bar per `step` seconds. */
export function timeToLogical(
  t: number,
  times: number[],
  step: number,
): number | null {
  const n = times.length;
  if (n === 0 || !(step > 0)) return null;
  if (t <= times[0]!) return (t - times[0]!) / step;
  if (t >= times[n - 1]!) return n - 1 + (t - times[n - 1]!) / step;
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid]! <= t) lo = mid;
    else hi = mid;
  }
  const span = times[hi]! - times[lo]!;
  return lo + (span > 0 ? (t - times[lo]!) / span : 0);
}

/** Inverse of timeToLogical. */
export function logicalToTime(
  l: number,
  times: number[],
  step: number,
): number | null {
  const n = times.length;
  if (n === 0 || !(step > 0)) return null;
  if (l <= 0) return times[0]! + l * step;
  if (l >= n - 1) return times[n - 1]! + (l - (n - 1)) * step;
  const lo = Math.floor(l);
  return times[lo]! + (l - lo) * (times[lo + 1]! - times[lo]!);
}

// ---------------------------------------------------------------- hit testing (pixels)

export interface Pt {
  x: number;
  y: number;
}

function distToSegment(p: Pt, a: Pt, b: Pt): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len2 = dx * dx + dy * dy;
  const u =
    len2 === 0
      ? 0
      : Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2));
  return Math.hypot(p.x - (a.x + u * dx), p.y - (a.y + u * dy));
}

/** How far (pixels) a click is from a drawing whose anchors are already in pixels. */
export function hitDistance(
  kind: Drawing["kind"],
  click: Pt,
  a: Pt,
  b?: Pt,
): number {
  if (kind === "hline") return Math.abs(click.y - a.y);
  if (!b) return Infinity;
  if (kind === "trend") return distToSegment(click, a, b);
  const x1 = Math.min(a.x, b.x);
  const x2 = Math.max(a.x, b.x);
  const y1 = Math.min(a.y, b.y);
  const y2 = Math.max(a.y, b.y);
  const inside =
    click.x >= x1 && click.x <= x2 && click.y >= y1 && click.y <= y2;
  return inside
    ? 0
    : Math.min(
        distToSegment(click, { x: x1, y: y1 }, { x: x2, y: y1 }),
        distToSegment(click, { x: x1, y: y2 }, { x: x2, y: y2 }),
        distToSegment(click, { x: x1, y: y1 }, { x: x1, y: y2 }),
        distToSegment(click, { x: x2, y: y1 }, { x: x2, y: y2 }),
      );
}

// ---------------------------------------------------------------- storage

const key = (symbol: string) => `ta.draw.${symbol}`;

export function loadDrawings(symbol: string): Drawing[] {
  try {
    const v = JSON.parse(localStorage.getItem(key(symbol)) ?? "[]") as unknown;
    return Array.isArray(v)
      ? (v as Drawing[]).filter((d) => d && d.a && d.kind)
      : [];
  } catch {
    return [];
  }
}

export function saveDrawings(symbol: string, d: Drawing[]): void {
  try {
    localStorage.setItem(key(symbol), JSON.stringify(d));
  } catch {
    /* storage full or blocked */
  }
}

// ---------------------------------------------------------------- rendering

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

/** A drawing as painted: the automatic FRVP becomes one per swing (the last big swing, then
 * each earlier one), every FRVP named "FRVP 1", "FRVP 2", ... (1 = the newest automatic one). */
type Shown = Drawing & {
  /** the saved drawing it comes from (clicks select that one) */
  owner: string;
  /** an FRVP's name, on its range, its POC and its yellow gaps */
  name?: string;
  /** what the automatic FRVP is anchored at */
  note?: string;
  /** an automatic FRVP from a swing price went past lately: drawn faded */
  broken?: boolean;
};

const DAY = (t: number) =>
  new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

/** Text at full strength on a faded (broken) FRVP, so its name and prices stay readable. */
function solid(ctx: CanvasRenderingContext2D, text: string, x: number, y: number): void {
  const a = ctx.globalAlpha;
  ctx.globalAlpha = 1;
  ctx.fillText(text, x, y);
  ctx.globalAlpha = a;
}

const alpha = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};

export class DrawingsPrimitive implements ISeriesPrimitive<Time> {
  constructor(private readonly slots: LabelSlots) {}

  private items: Drawing[] = [];
  private draft: Drawing | null = null;
  private selected: string | null = null;
  private times: number[] = [];
  private step = 60;
  private candles: OHLCV[] = [];
  /** 30m candles for finding the swings (any chart timeframe); the chart's own until loaded */
  private swingBars: OHLCV[] = [];
  private names: (() => void)[] = []; // printed after every shape, so no band covers a name
  private labels = true; // text labels on drawings (the "Labels" chip)
  private profiles = new Map<string, Profile | null>();
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private request: (() => void) | null = null;
  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (t: Target) => this.paint(t),
  };
  private readonly view: IPrimitivePaneView = {
    zOrder: () => "top",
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

  set(items: Drawing[], draft: Drawing | null, selected: string | null): void {
    this.items = items;
    this.draft = draft;
    this.selected = selected;
    this.request?.();
  }

  setBars(times: number[], stepSec: number): void {
    this.times = times;
    this.step = stepSec;
    this.request?.();
  }

  /** The chart's candles, for volume profiles (FRVP drawings). */
  /** Show or hide the text labels (lines and profiles stay). */
  setLabels(on: boolean): void {
    this.labels = on;
    this.request?.();
  }

  setCandles(c: OHLCV[]): void {
    this.candles = c;
    this.profiles.clear();
    this.request?.();
  }

  /** The 30m candles the automatic FRVP finds its swings on, whatever the chart's timeframe. */
  setSwingCandles(c: OHLCV[]): void {
    this.swingBars = c;
    this.request?.();
  }

  private swingSource(): OHLCV[] {
    return this.swingBars.length ? this.swingBars : this.candles;
  }

  /** A drawing with its anchors as of now: a live FRVP gets today's range (null until the
   * chart holds yesterday's and today's candles); anything else as it is. */
  resolve(d: Drawing): Drawing | null {
    if (!d.auto) return d;
    const s = swingLeg(this.swingSource()); // the last big swing (auto, live)
    if (!s) return null;
    return { ...d, a: { t: s.from, p: s.high }, b: { t: s.to, p: s.low } };
  }

  /** Every drawing as painted (see Shown): the automatic FRVP first (the last big swing, then
   * the earlier swings, newest first, each on to the latest candle), then the rest. */
  shown(): Shown[] {
    const all = this.draft ? [...this.items, this.draft] : this.items;
    const autos: Shown[] = [];
    const rest: Shown[] = [];
    for (const item of all) {
      const d = this.resolve(item);
      if (!d) continue;
      if (!item.auto) {
        rest.push({ ...d, owner: item.id });
        continue;
      }
      autos.push({ ...d, owner: item.id, note: "last big swing (auto, live)" });
      const last = this.candles[this.candles.length - 1];
      if (!last) continue;
      for (const p of swingChain(this.swingSource()).reverse())
        autos.push({
          ...d,
          id: `${item.id}~${p.time}`,
          owner: item.id,
          a: { t: p.time, p: p.price },
          b: { t: last.time, p: p.price },
          note: `swing ${p.kind} ${DAY(p.time)} (auto, live)`,
        });
      // the dips / tops price ran through in the last day, faded (newest first)
      for (const p of brokenSwings(this.swingSource()).reverse())
        autos.push({
          ...d,
          id: `${item.id}~${p.time}`,
          owner: item.id,
          a: { t: p.time, p: p.price },
          b: { t: last.time, p: p.price },
          note: `swing ${p.kind} ${DAY(p.time)}, broken ${DAY(p.brokeAt)} (auto, faded)`,
          broken: true,
        });
    }
    let n = 0;
    return [...autos, ...rest].map((d) =>
      d.kind === "frvp" ? { ...d, name: `FRVP ${++n}${d.broken ? " (broken)" : ""}` } : d,
    );
  }

  /** Every painted FRVP's name, POC and yellow gaps (for the trading panel's levels list). */
  frvpLevels(): { name: string; poc: number; gaps: { lo: number; hi: number }[] }[] {
    const out: { name: string; poc: number; gaps: { lo: number; hi: number }[] }[] = [];
    for (const d of this.shown()) {
      if (d.kind !== "frvp") continue;
      const pr = this.profileOf(d);
      if (pr) out.push({ name: d.name ?? "FRVP", poc: pr.poc, gaps: pr.gaps });
    }
    return out;
  }

  /** The profile of an FRVP drawing over its time range (cached until the candles change). */
  profileOf(d: Drawing): Profile | null {
    if (!d.b) return null;
    const key = `${d.id}:${d.a.t}:${d.b.t}`;
    if (!this.profiles.has(key))
      this.profiles.set(key, computeProfile(this.candles, d.a.t, d.b.t));
    return this.profiles.get(key) ?? null;
  }

  /** Anchor -> pixel (CSS px), or null when off the price scale. */
  toPoint(a: Anchor): Pt | null {
    if (!this.chart || !this.series) return null;
    const l = timeToLogical(a.t, this.times, this.step);
    const x = l === null ? null : this.logicalX(l);
    const y = this.series.priceToCoordinate(a.p);
    return x === null || y === null ? null : { x, y };
  }

  /** Bar position -> x. The chart answers 0 for a position between two bars (a 30m point on
   * a 7m chart), so fractions are interpolated between the bars either side. */
  logicalX(l: number): number | null {
    const ts = this.chart?.timeScale();
    if (!ts) return null;
    const lo = Math.floor(l);
    const x0 = ts.logicalToCoordinate(lo as Logical);
    if (l === lo || x0 === null) return x0;
    const x1 = ts.logicalToCoordinate((lo + 1) as Logical);
    return x1 === null ? null : x0 + (x1 - x0) * (l - lo);
  }

  /** Pixel (CSS px) -> anchor. */
  toAnchor(x: number, y: number): Anchor | null {
    if (!this.chart || !this.series) return null;
    const l = this.chart.timeScale().coordinateToLogical(x);
    const p = this.series.coordinateToPrice(y);
    const t = l === null ? null : logicalToTime(l, this.times, this.step);
    return t === null || p === null ? null : { t, p };
  }

  /** The drawing nearest a click, within `tol` pixels. */
  hit(x: number, y: number, tol = 6): string | null {
    let best: { id: string; d: number } | null = null;
    for (const d of this.shown()) {
      if (this.draft && d.owner === this.draft.id) continue;
      if (d.kind === "frvp") {
        // an FRVP is hit anywhere in its range, between the profile's high and low
        const pr = this.profileOf(d);
        const pa = pr && d.b ? this.toPoint({ t: d.a.t, p: pr.top }) : null;
        const pb = pr && d.b ? this.toPoint({ t: d.b.t, p: pr.bottom }) : null;
        if (!pa || !pb) continue;
        const dist = hitDistance("box", { x, y }, pa, pb);
        if (dist <= tol && (!best || dist < best.d))
          best = { id: d.owner, d: dist };
        continue;
      }
      const a = this.toPoint(d.a);
      const b = d.b ? this.toPoint(d.b) : undefined;
      if (!a || (d.kind !== "hline" && !b)) continue;
      const dist = hitDistance(d.kind, { x, y }, a, b ?? undefined);
      if (dist <= tol && (!best || dist < best.d)) best = { id: d.owner, d: dist };
    }
    return best?.id ?? null;
  }

  private paint(target: Target): void {
    const all = this.shown();
    if (!all.length) return;
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      const tr = vr * textScale(); // the names grow with the text size
      const W = scope.bitmapSize.width;
      this.names = [];
      for (const d of all) {
        const a = this.toPoint(d.a);
        const b = d.b ? this.toPoint(d.b) : null;
        if (!a) continue;
        const isDraft = !!this.draft && d.owner === this.draft.id;
        const sel = d.owner === this.selected || isDraft;
        if (d.kind === "frvp") {
          if (!b) continue;
          ctx.globalAlpha = d.broken && !sel ? 0.55 : 1;
          this.paintProfile(ctx, d, a, b, hr, vr, W, scope.bitmapSize.height, sel);
          ctx.globalAlpha = 1;
          continue;
        }
        ctx.strokeStyle = d.color;
        // the automatic trend lines (rays) a little thicker, to stand out
        ctx.lineWidth = Math.round((sel ? 2.5 : d.ray ? 2.5 : 1.5) * hr);
        ctx.setLineDash(isDraft ? [5 * hr, 4 * hr] : []);
        if (d.kind === "hline") {
          ctx.beginPath();
          ctx.moveTo(0, a.y * vr);
          ctx.lineTo(W, a.y * vr);
          ctx.stroke();
          const label = d.a.p.toFixed(d.a.p >= 100 ? 1 : 4);
          ctx.font = `${Math.round(11 * tr)}px system-ui, sans-serif`;
          const w = ctx.measureText(label).width + 8 * hr;
          ctx.fillStyle = d.color;
          ctx.fillRect(W - w - 4 * hr, a.y * vr - 8 * tr, w, 16 * tr);
          ctx.fillStyle = "#0b1016";
          ctx.fillText(label, W - w, a.y * vr + 4 * tr);
        } else if (b) {
          if (d.kind === "trend") {
            let [ex, ey] = [b.x * hr, b.y * vr];
            if (d.ray && b.x !== a.x) {
              // on to the right edge (the price axis), at the same slope
              ex = W;
              ey = (a.y + ((b.y - a.y) * (W / hr - a.x)) / (b.x - a.x)) * vr;
            }
            ctx.beginPath();
            if (d.dashed) ctx.setLineDash([6 * hr, 4 * hr]);
            ctx.moveTo(a.x * hr, a.y * vr);
            ctx.lineTo(ex, ey);
            ctx.stroke();
            ctx.setLineDash([]);
            if (d.label && this.labels) {
              ctx.font = `bold ${Math.round(11 * tr)}px system-ui, sans-serif`;
              const tw = ctx.measureText(d.label).width;
              const right = Math.min(ex, W) - tw - 96 * hr; // clear of the EMA tags
              // along the line, from the right: above it, below it, then a step to the left
              const spots: [number, number][] = [];
              for (let i = 0; i < 8; i++) {
                const lx = right - i * (tw / 2 + 12 * hr);
                if (i && lx < Math.min(a.x, b.x) * hr) break;
                const ly =
                  a.x === b.x
                    ? ey
                    : (a.y + ((b.y - a.y) * (lx / hr - a.x)) / (b.x - a.x)) * vr;
                spots.push([lx, ly - 17 * tr], [lx, ly + 6 * vr]);
              }
              const at = this.slots.place(spots, tw, 13 * tr, W, scope.bitmapSize.height);
              ctx.fillStyle = d.color;
              if (at) ctx.fillText(d.label, at[0], at[1] + 11 * tr);
            }
          } else {
            const x = Math.min(a.x, b.x) * hr;
            const y = Math.min(a.y, b.y) * vr;
            const w = Math.abs(b.x - a.x) * hr;
            const h = Math.abs(b.y - a.y) * vr;
            ctx.fillStyle = alpha(d.color, sel ? 0.22 : 0.14);
            ctx.fillRect(x, y, w, h);
            ctx.strokeRect(x, y, w, h);
          }
        }
        if (sel) {
          ctx.fillStyle = d.color;
          for (const p of b ? [a, b] : [a]) {
            ctx.beginPath();
            ctx.arc(p.x * hr, p.y * vr, 4 * hr, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
      ctx.setLineDash([]);
      this.names.forEach((print) => print());
    });
  }

  /** FRVP: shaded range, up / down volume bars from its left edge, POC, value area and the
   * major low-volume gaps in yellow, carried to the right edge of the chart. */
  private paintProfile(
    ctx: CanvasRenderingContext2D,
    d: Shown,
    a: Pt,
    b: Pt,
    hr: number,
    vr: number,
    W: number,
    H: number,
    sel: boolean,
  ): void {
    const tr = vr * textScale();
    const pr = this.profileOf(d);
    const s = this.series;
    if (!pr || !s) return;
    const Y = (p: number) => {
      const y = s.priceToCoordinate(p);
      return y === null ? null : y * vr;
    };
    const x1 = Math.min(a.x, b.x) * hr;
    const x2 = Math.max(a.x, b.x) * hr;
    const yTop = Y(pr.top);
    const yBot = Y(pr.bottom);
    if (yTop === null || yBot === null) return;
    // a name at the first free place ([left, baseline]), never on top of another
    const put = (text: string, size: number, at: [number, number][]) => {
      const spots = at.map(([x, y]): [number, number] => [x, y - size * tr]);
      const free = this.slots.place(spots, ctx.measureText(text).width, (size + 3) * tr, W, H);
      if (!free) return;
      const { font, fillStyle } = ctx;
      this.names.push(() => {
        ctx.font = font;
        ctx.fillStyle = fillStyle;
        solid(ctx, text, free[0], free[1] + size * tr);
      });
    };
    ctx.fillStyle = alpha(d.color, sel ? 0.1 : 0.06);
    ctx.fillRect(x1, yTop, x2 - x1, yBot - yTop);
    // low-volume gaps (yellow), from the range to the right edge
    for (const g of pr.gaps) {
      const gy1 = Y(g.hi);
      const gy2 = Y(g.lo);
      if (gy1 === null || gy2 === null) continue;
      ctx.fillStyle = "rgba(250, 204, 21, 0.28)";
      ctx.fillRect(x1, gy1, W - x1, gy2 - gy1);
      ctx.strokeStyle = "rgba(161, 98, 7, 0.9)";
      ctx.lineWidth = Math.round(1 * hr);
      ctx.strokeRect(x1, gy1, W - x1, gy2 - gy1);
      if (d.name && this.labels) {
        // which FRVP the gap belongs to, near the price axis (clear of the EMA tags)
        ctx.font = `bold ${Math.round(10 * tr)}px system-ui, sans-serif`;
        const tw = ctx.measureText(d.name).width;
        ctx.fillStyle = "rgba(161, 98, 7, 1)";
        const gx = Math.max(x1 + 4 * hr, W - tw - 96 * hr);
        put(d.name, 10, [0, 1, 2, 3].map((i) => [gx - i * (tw + 10 * hr), (gy1 + gy2) / 2 + 4 * tr]));
      }
    }
    // the histogram: up volume (teal) then down volume (red), up to 35 % of the range
    const L = Math.max(40 * hr, (x2 - x1) * 0.35);
    for (const r of pr.rows) {
      const ry1 = Y(r.hi);
      const ry2 = Y(r.lo);
      if (ry1 === null || ry2 === null) continue;
      const h = Math.max(1, ry2 - ry1 - 1 * vr);
      const lu = (r.up / pr.max) * L;
      const ld = (r.down / pr.max) * L;
      ctx.fillStyle = "rgba(45, 196, 191, 0.6)";
      ctx.fillRect(x1, ry1, lu, h);
      ctx.fillStyle = "rgba(240, 82, 110, 0.6)";
      ctx.fillRect(x1 + lu, ry1, ld, h);
    }
    // POC (solid). Its own value-area edges aren't drawn: the chart shows one value area,
    // the 3-day one the strategy uses (two sets of VAH / VAL lines were confusing)
    const line = (p: number, w: number, dash: number[], label: string) => {
      const y = Y(p);
      if (y === null) return;
      ctx.strokeStyle = label.includes("POC") ? "#f97316" : d.color; // orange: dark and light themes
      ctx.lineWidth = Math.round(w * hr);
      ctx.setLineDash(dash);
      ctx.beginPath();
      ctx.moveTo(x1, y);
      ctx.lineTo(x2, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (!this.labels) return;
      ctx.font = `${Math.round(10 * tr)}px system-ui, sans-serif`;
      ctx.fillStyle = ctx.strokeStyle;
      // beside the line's end; two lines at nearly the same price: above, then below each other
      const right = Math.min(x2 + 4 * hr, W - ctx.measureText(label).width - 96 * hr);
      const beside = right >= x2 ? [3] : []; // no room beside it: over or under the line
      put(label, 10, [...beside, -7, 16, -21, 30].map((dy) => [right, y + dy * tr]));
    };
    line(pr.poc, 2, [], `${d.name ? d.name + " " : ""}POC ${pr.poc.toFixed(1)}`);
    if ((d.name || d.note) && this.labels) {
      ctx.font = `${Math.round(10 * tr)}px system-ui, sans-serif`;
      ctx.fillStyle = d.color;
      const head = [d.name, d.note].filter(Boolean).join(" · ");
      put(head, 10, [16, 30, 44].map((dy) => [Math.max(x1, 0) + 4 * hr, yTop - dy * tr]));
    }
    if (!pr.byVolume) {
      ctx.fillStyle = d.color;
      solid(ctx, 
        "time profile (no volume in these candles)",
        x1 + 4 * hr,
        yTop - 4 * vr,
      );
    }
    if (sel) {
      ctx.strokeStyle = d.color;
      ctx.lineWidth = Math.round(1.5 * hr);
      ctx.strokeRect(x1, yTop, x2 - x1, yBot - yTop);
    }
  }
}
