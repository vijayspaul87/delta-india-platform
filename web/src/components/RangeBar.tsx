/** Where the price is between a position's stop-loss (left, red) and take-profit (right,
 * green): white marker = price, grey tick = entry. Used by the bot card and Positions. */
export function rangeProgress(
  dir: 1 | -1,
  sl: number,
  tp: number,
  p: number,
): number {
  const span = (tp - sl) * dir;
  return span ? Math.min(1, Math.max(0, ((p - sl) * dir) / span)) : 0.5;
}

/** Profit in multiples of the risk (entry -> stop distance); null without a stop. */
export function rMultiple(
  dir: 1 | -1,
  entry: number,
  sl: number | null,
  p: number,
): number | null {
  if (sl === null || !entry || entry === sl) return null;
  return ((p - entry) * dir) / Math.abs(entry - sl);
}

export function RangeBar({
  dir,
  entry,
  sl,
  tp,
  price,
  fmt,
}: {
  dir: 1 | -1;
  entry: number;
  sl: number;
  tp: number;
  price: number | null;
  fmt: (v: number) => string;
}) {
  return (
    <div
      className="bot-range"
      aria-label="Price between stop-loss and take-profit"
    >
      <span className="bot-range-bar">
        {price !== null && (
          <i style={{ left: `${rangeProgress(dir, sl, tp, price) * 100}%` }} />
        )}
        <em
          style={{ left: `${rangeProgress(dir, sl, tp, entry) * 100}%` }}
          title="entry"
        />
      </span>
      <span className="small neg">SL {fmt(sl)}</span>
      <span className="small muted">{price !== null ? fmt(price) : "—"}</span>
      <span className="small pos">TP {fmt(tp)}</span>
    </div>
  );
}
