import type { SeriesMarker, Time } from "lightweight-charts";

/** Where names are already printed on a chart pane in this frame. The zones paint first and start
 * a new frame; the drawings after them take the free places, so no name lands on another. */
export class LabelSlots {
  private used: [number, number, number, number][] = [];

  /** `reserve`: a box nothing may be printed on (the trend box in the corner). */
  begin(reserve?: [number, number, number, number]): void {
    this.used = reserve ? [reserve] : [];
  }

  /** The first of `spots` ([left, top]) where a w x h label is inside the pane and free (taken
   * from then on), or null: better no name than one on top of another. */
  place(spots: [number, number][], w: number, h: number, W: number, H: number): [number, number] | null {
    for (const [x, y] of spots) {
      if (x < 0 || y < 0 || x + w > W || y + h > H) continue;
      if (this.used.some(([a, b, c, d]) => x < a + c && a < x + w && y < b + d && b < y + h)) continue;
      this.used.push([x, y, w, h]);
      return [x, y];
    }
    return null;
  }
}

/** Buy / sell signals keep their words before structure marks do. */
const rank = (m: SeriesMarker<Time>) => (/^(BUY|SELL|L|S|TP)/.test(m.text ?? "") ? 0 : 1);

/** Marker words closer than `gap` seconds on the same side of the candles would print over each
 * other: the signal, then the newest, keeps its word; the others stay as a bare mark. */
export function thinLabels(marks: SeriesMarker<Time>[], gap: number): SeriesMarker<Time>[] {
  const kept: SeriesMarker<Time>[] = [];
  const order = marks
    .filter((m) => m.text)
    .sort((a, b) => rank(a) - rank(b) || (b.time as number) - (a.time as number));
  for (const m of order)
    if (!kept.some((k) => k.position === m.position && Math.abs((k.time as number) - (m.time as number)) < gap))
      kept.push(m);
  const on = new Set(kept);
  return marks.map((m) => (!m.text || on.has(m) ? m : { ...m, text: "" }));
}
