import { useEffect, useState } from "react";
import { isStrong, isWeakerIdea, type AlertRoute } from "../alertRoute";
import { useQuery } from "../hooks";
import { live, type LiveEvent } from "../stream";
import { loadPrefs, play, type PopupLevel } from "../sounds";
import { safeLink } from "./MarketNews";

export interface Urgent {
  id: string;
  kind: string;
  title: string;
  body: string;
  link?: string;
  at: number;
  critical?: boolean;
}

/** Alert kinds whose order sound already plays (sounds.ts): no second chime for them. */
const ORDER_SOUNDED = [
  "fill",
  "position.opened",
  "position.closed",
  "kill.manual",
  "kill.auto",
  "kill.executed",
];

const MAX = 4;
const AUTO_HIDE_MS = 10_000;

/** Alerts that always pop up: macro releases (CPI, FOMC ...) and BTC fast moves. */
const POP_KINDS = [
  "econ.event",
  "btc.move",
  "signal.ob",
  "signal.retest",
  "signal.failed",
  "signal.confluence",
];

/** Which live alerts interrupt you: every critical alert, critical news, calendar and BTC moves. */
export function toUrgent(
  e: LiveEvent,
  now = Date.now(),
  level: PopupLevel = "critical",
  strongOnly = false,
): Urgent | null {
  if (e.stream !== "alerts") return null;
  const d = e.data;
  if (strongOnly && isWeakerIdea(e.kind, d)) return null;
  const critical =
    d.severity === "critical" ||
    (e.kind === "news.major" && d.critical === true) ||
    isStrong(e.kind, d) ||
    POP_KINDS.includes(e.kind);
  const wanted =
    critical ||
    level === "all" ||
    (level === "important" && d.severity === "important");
  if (!wanted) return null;
  const title = String(d.title ?? e.kind).replace(
    /^(Crypto|Forex|World): /,
    "",
  );
  const body =
    e.kind === "econ.event"
      ? `${String(d.events ?? "")} ${String(d.note ?? "")}`.trim()
      : e.kind === "signal.ob" ||
          e.kind === "signal.retest" ||
          e.kind === "signal.failed" ||
          e.kind === "signal.confluence"
        ? `entry ${String(d.entry)} · stop ${String(d.stop)} · targets ${String(d.target_2r)} (2R) / ${String(d.target_4r)} (4R)`
        : e.kind === "btc.move"
          ? `From ${String(d.from ?? "?")} to ${String(d.price ?? "?")}`
          : e.kind === "news.major"
            ? `${String(d.source ?? "")} · ${String(d.topic ?? "")} · why: ${String(d.why ?? "")}`
            : Object.entries(d)
                .filter(
                  ([k, v]) =>
                    ![
                      "severity",
                      "title",
                      "agent",
                      "mm_actions",
                      "link",
                    ].includes(k) &&
                    v != null &&
                    typeof v !== "object",
                )
                .slice(0, 4)
                .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
                .join(" · ");
  return {
    critical: d.severity === "critical",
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
  const route = useQuery<AlertRoute>("/push/route", { pollMs: 300_000 });
  const strongOnly = route.data?.strong_only ?? true;
  useEffect(
    () =>
      live.onEvent((e) => {
        const prefs = loadPrefs();
        const u = toUrgent(e, Date.now(), prefs.popups, strongOnly);
        if (!u) return;
        setItems((xs) => [u, ...xs].slice(0, MAX));
        if (!ORDER_SOUNDED.includes(u.kind))
          play(u.critical ? "urgent" : "alert", prefs);
        // non-critical pop-ups go away by themselves; critical ones wait for you
        if (!u.critical)
          setTimeout(
            () => setItems((xs) => xs.filter((x) => x.id !== u.id)),
            AUTO_HIDE_MS,
          );
      }),
    [strongOnly],
  );
  if (!items.length) return null;
  return (
    <div className="urgent" role="alertdialog" aria-label="Urgent">
      {items.map((u) => (
        <div key={u.id} className="urgent-item">
          <div className="urgent-head">
            <b>{u.title}</b>
            <button
              className="small"
              aria-label="Dismiss"
              onClick={() => setItems((xs) => xs.filter((x) => x.id !== u.id))}
            >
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
