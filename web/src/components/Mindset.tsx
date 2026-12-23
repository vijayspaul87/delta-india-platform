// A slow scrolling strip of trading-psychology reminders: first what fits the moment
// (losing or winning streak, the day's result, an open position), then general discipline.
// Pauses on hover; still for "reduce motion"; can be hidden.
import { useState } from "react";
import type { Dec, Pnl } from "../api";
import { num } from "../format";
import { useQuery } from "../hooks";
import { GENERAL, nudges, overallMood, type Mood } from "../mindset";
import { AiSpend } from "./AiSpend";

const KEY = "ta.mindset.hidden";
const TAG: Record<Mood, string> = {
  stop: "Pause",
  careful: "Steady",
  good: "Well done",
  steady: "Mindset",
};

function loadHidden(): boolean {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

export function MindsetTicker() {
  const [hidden, setHiddenState] = useState(loadHidden);
  const setHidden = (h: boolean) => {
    setHiddenState(h);
    try {
      localStorage.setItem(KEY, h ? "1" : "0");
    } catch {
      /* ignore */
    }
  };
  const pnl = useQuery<Pnl>(hidden ? null : "/pnl?period=day", {
    topics: ["fills", "positions"],
    pollMs: 60_000,
  });
  const j = useQuery<{ status: string; net: Dec }[]>(
    hidden ? null : "/journal?limit=10",
    { topics: ["fills"] },
  );
  if (hidden)
    return (
      <>
        <AiSpend row />
        <button
          type="button"
          className="mindset-pill"
          onClick={() => setHidden(false)}
        >
          Show mindset tips
        </button>
      </>
    );
  const n = nudges({
    dayChange: num(pnl.data?.equity_change),
    dayStart: num(pnl.data?.equity_start),
    recent: (j.data ?? [])
      .filter((t) => t.status === "closed")
      .map((t) => num(t.net) ?? 0),
    openUpnl:
      pnl.data && num(pnl.data.unrealized_pnl) !== 0
        ? num(pnl.data.unrealized_pnl)
        : null,
  });
  const mood = overallMood(n);
  // rotate the general lines by the hour, so the strip changes through the day
  const k = new Date().getHours() % GENERAL.length;
  const general = [...GENERAL.slice(k), ...GENERAL.slice(0, k)];
  const items = [...n.map((x) => x.text), ...general];
  const secs = Math.max(60, Math.round(items.join(" ").length / 9));
  const line = (hide: boolean) => (
    <span className="mindset-run" aria-hidden={hide || undefined}>
      {items.map((t, i) => (
        <span
          key={i}
          className={
            i < n.length ? `mindset-item now ${n[i]!.mood}` : "mindset-item"
          }
        >
          {t}
        </span>
      ))}
    </span>
  );
  return (
    <div
      className={`mindset ${mood}`}
      role="region"
      aria-label="Mindset"
      data-testid="mindset"
    >
      <AiSpend row />
      <span className="mindset-tag">{TAG[mood]}</span>
      <div className="mindset-viewport">
        <div
          className="mindset-track"
          style={{ animationDuration: `${secs}s` }}
        >
          {line(false)}
          {line(true)}
        </div>
      </div>
      <button
        type="button"
        className="mindset-close"
        aria-label="Hide mindset tips"
        onClick={() => setHidden(true)}
      >
        ×
      </button>
    </div>
  );
}
