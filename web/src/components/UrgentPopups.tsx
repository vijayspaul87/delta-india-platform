import { useEffect, useState } from "react";
import { live, type LiveEvent } from "../stream";
import { safeLink } from "./MarketNews";

export interface Urgent {
  id: string;
  kind: string;
  title: string;
  body: string;
  link?: string;
  at: number;
}

const MAX = 4;

/** Alerts that always pop up: macro releases (CPI, FOMC ...) and BTC fast moves. */
const POP_KINDS = ["econ.event", "btc.move", "signal.ob"];

/** Which live alerts interrupt you: every critical alert, critical news, calendar and BTC moves. */
export function toUrgent(e: LiveEvent, now = Date.now()): Urgent | null {
  if (e.stream !== "alerts") return null;
  const d = e.data;
  const critical =
    d.severity === "critical" || (e.kind === "news.major" && d.critical === true) || POP_KINDS.includes(e.kind);
  if (!critical) return null;
  const title = String(d.title ?? e.kind).replace(/^(Crypto|Forex|World): /, "");
  const body =
    e.kind === "econ.event"
      ? `${String(d.events ?? "")} ${String(d.note ?? "")}`.trim()
      : e.kind === "signal.ob"
        ? `entry ${String(d.entry)} · stop ${String(d.stop)} · targets ${String(d.target_2r)} (2R) / ${String(d.target_4r)} (4R)`
        : e.kind === "btc.move"
        ? `From ${String(d.from ?? "?")} to ${String(d.price ?? "?")}`
        : e.kind === "news.major"
      ? `${String(d.source ?? "")} · ${String(d.topic ?? "")} · why: ${String(d.why ?? "")}`
      : Object.entries(d)
          .filter(([k, v]) => !["severity", "title", "agent", "mm_actions", "link"].includes(k) && v != null && typeof v !== "object")
          .slice(0, 4)
          .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
          .join(" · ");
  return {
    id: `${e.kind}:${now}:${Math.random().toString(36).slice(2, 7)}`,
    kind: e.kind,
    title: e.kind === "news.major" ? `News: ${title}` : title,
    body,
    link: typeof d.link === "string" ? safeLink(d.link) : undefined,
    at: now,
  };
}

/** Pop-ups for urgent things (critical alerts, critical news); they stay until dismissed. */
export function UrgentPopups() {
  const [items, setItems] = useState<Urgent[]>([]);
  useEffect(
    () =>
      live.onEvent((e) => {
        const u = toUrgent(e);
        if (u) setItems((xs) => [u, ...xs].slice(0, MAX));
      }),
    [],
  );
  if (!items.length) return null;
  return (
    <div className="urgent" role="alertdialog" aria-label="Urgent">
      {items.map((u) => (
        <div key={u.id} className="urgent-item">
          <div className="urgent-head">
            <b>{u.title}</b>
            <button className="small" aria-label="Dismiss" onClick={() => setItems((xs) => xs.filter((x) => x.id !== u.id))}>
              ×
            </button>
          </div>
          {u.body && <div className="small">{u.body}</div>}
          <div className="muted small">
            {new Date(u.at).toLocaleTimeString()}
            {u.link && (
              <>
                {" · "}
                <a href={u.link} target="_blank" rel="noopener noreferrer">
                  Open
                </a>
              </>
            )}
          </div>
        </div>
      ))}
      {items.length > 1 && (
        <button className="small" onClick={() => setItems([])}>
          Dismiss all
        </button>
      )}
    </div>
  );
}
