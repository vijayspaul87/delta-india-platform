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

export type Tool = "cursor" | "trend" | "hline" | "box";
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

const alpha = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};

export class DrawingsPrimitive implements ISeriesPrimitive<Time> {
  private items: Drawing[] = [];
  private draft: Drawing | null = null;
  private selected: string | null = null;
  private times: number[] = [];
  private step = 60;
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

  /** Anchor -> pixel (CSS px), or null when off the price scale. */
  toPoint(a: Anchor): Pt | null {
    if (!this.chart || !this.series) return null;
    const l = timeToLogical(a.t, this.times, this.step);
    const x =
      l === null
        ? null
        : this.chart.timeScale().logicalToCoordinate(l as Logical);
    const y = this.series.priceToCoordinate(a.p);
    return x === null || y === null ? null : { x, y };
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
    for (const d of this.items) {
      const a = this.toPoint(d.a);
      const b = d.b ? this.toPoint(d.b) : undefined;
      if (!a || (d.kind !== "hline" && !b)) continue;
      const dist = hitDistance(d.kind, { x, y }, a, b ?? undefined);
      if (dist <= tol && (!best || dist < best.d)) best = { id: d.id, d: dist };
    }
    return best?.id ?? null;
  }

  private paint(target: Target): void {
    const all = this.draft ? [...this.items, this.draft] : this.items;
    if (!all.length) return;
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      const W = scope.bitmapSize.width;
      for (const d of all) {
        const a = this.toPoint(d.a);
        const b = d.b ? this.toPoint(d.b) : null;
        if (!a) continue;
        const sel = d.id === this.selected || d === this.draft;
        ctx.strokeStyle = d.color;
        ctx.lineWidth = Math.round((sel ? 2.5 : 1.5) * hr);
        ctx.setLineDash(d === this.draft ? [5 * hr, 4 * hr] : []);
        if (d.kind === "hline") {
          ctx.beginPath();
          ctx.moveTo(0, a.y * vr);
          ctx.lineTo(W, a.y * vr);
          ctx.stroke();
          const label = d.a.p.toFixed(d.a.p >= 100 ? 1 : 4);
          ctx.font = `${Math.round(11 * vr)}px system-ui, sans-serif`;
          const w = ctx.measureText(label).width + 8 * hr;
          ctx.fillStyle = d.color;
          ctx.fillRect(W - w - 4 * hr, a.y * vr - 8 * vr, w, 16 * vr);
          ctx.fillStyle = "#0b1016";
          ctx.fillText(label, W - w, a.y * vr + 4 * vr);
        } else if (b) {
          if (d.kind === "trend") {
            ctx.beginPath();
            ctx.moveTo(a.x * hr, a.y * vr);
            ctx.lineTo(b.x * hr, b.y * vr);
            ctx.stroke();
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
    });
  }
}
