// "What's happening" on the chart, in plain words, for free: GET /market/story adds up the
// trend, momentum, smart money structure, big trades and walls with fixed rules (no AI,
// engine/analysis/story.py) and says who is in control and what fits. Jarvis reads the same
// summary with its `chart_story` tool. "Ask Jarvis for more" hands over to the chart chat,
// which does use the AI.
import { useEffect, useState } from "react";
import { useQuery } from "../hooks";
import { RES_MIN } from "../chartTime";

export interface StoryPoint {
  topic: string;
  /** +1 favours buyers, -1 sellers, 0 neutral */
  tone: number;
  text: string;
}

export interface Story {
  symbol: string;
  price: number | null;
  tone: number;
  headline: string;
  points: StoryPoint[];
  bottom_line: string;
  /** BUY / SELL / WAIT with where to get in, the stop and the target: a reading, not an order */
  call?: { side: "BUY" | "SELL" | "WAIT"; text: string };
  ts: number;
  minutes?: number;
}

export const CHART_ASK_EVENT = "ta:chart-ask";

export function toneClass(t: number): string {
  return t > 0 ? "up" : t < 0 ? "down" : "flat";
}

/** The chart's timeframe in minutes for the story (structure is read up to 4h). */
export function storyMinutes(res: string): number {
  return Math.min(Math.max(Math.round(RES_MIN[res] ?? 15), 1), 240);
}

export function ChartStory({
  symbol,
  res,
  launch,
  onLaunch,
}: {
  symbol: string;
  res: string;
  /** show the Explain button (the dock is open) */
  launch: boolean;
  onLaunch: () => void;
}) {
  const [open, setOpen] = useState(false);
  const minutes = storyMinutes(res);
  const q = useQuery<Story>(
    open
      ? `/market/story?symbol=${encodeURIComponent(symbol)}&minutes=${minutes}`
      : null,
    { pollMs: 30_000 },
  );
  const d = q.data?.symbol === symbol ? q.data : undefined;

  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open]);

  if (!open)
    return !launch ? null : (
      <button
        type="button"
        className="primary chart-story-launch"
        aria-label="What's happening on this chart"
        title="What's happening on this chart, in plain words (free, no AI)"
        onClick={() => {
          setOpen(true);
          onLaunch();
        }}
      >
        💡 Explain
      </button>
    );

  const askMore = () =>
    window.dispatchEvent(
      new CustomEvent(CHART_ASK_EVENT, { detail: "Analyse this chart" }),
    );

  return (
    <div
      className="chart-story"
      role="dialog"
      aria-label="What's happening on this chart"
      data-testid="chart-story"
    >
      <div className="chart-story-bar">
        <span>
          What's happening · <b>{symbol}</b>
        </span>
        <button
          type="button"
          className="small-btn"
          aria-label="Close"
          onClick={() => setOpen(false)}
        >
          ×
        </button>
      </div>
      <div className="chart-story-body">
        {!d && q.error && <p className="muted">Could not read the chart: {q.error}</p>}
        {!d && !q.error && <p className="muted">Reading the chart…</p>}
        {d && (
          <>
            <h3 className={`chart-story-head ${toneClass(d.tone)}`}>{d.headline}</h3>
            {d.call && (
              <p className="chart-story-call" data-testid="chart-story-call">
                <b className={`call-${d.call.side.toLowerCase()}`}>{d.call.side}</b>{" "}
                {d.call.text}
              </p>
            )}
            <ul className="chart-story-points">
              {d.points.map((p) => (
                <li key={p.topic} className={toneClass(p.tone)}>
                  <b>{p.topic}:</b> {p.text}
                </li>
              ))}
            </ul>
            <p className="chart-story-bottom">
              <b>Bottom line:</b> {d.bottom_line}
            </p>
            <p className="chart-story-foot muted">
              Updated{" "}
              {new Date(d.ts * 1000).toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
              })}{" "}
              · rules only, free · a reading of the data, not advice
            </p>
          </>
        )}
        <button type="button" className="small" onClick={askMore}>
          Ask Jarvis for more (uses AI)
        </button>
      </div>
    </div>
  );
}
