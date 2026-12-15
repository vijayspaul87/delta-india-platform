import { useState } from "react";
import type { EconEvent, NewsItem, NewsTopic } from "../api";
import { ago } from "../format";
import { useNow, useQuery } from "../hooks";
import { Link } from "../router";
import { Badge, Card, Empty, ErrorText, Tabs } from "./ui";

const TOPIC_KIND: Record<NewsTopic, string> = { crypto: "info", forex: "", world: "important" };

const TOPICS = [
  ["all", "All"],
  ["crypto", "Crypto"],
  ["forex", "Forex / macro"],
  ["world", "World"],
] as const;
type Filter = (typeof TOPICS)[number][0];

/** Only http(s) links are rendered (feed content is untrusted). */
export function safeLink(url: string): string | undefined {
  return /^https?:\/\//i.test(url) ? url : undefined;
}

export function newsPath(filter: Filter, majorOnly: boolean, criticalOnly = false): string {
  const q = new URLSearchParams({ hours: "24", limit: criticalOnly ? "5" : "50" });
  if (filter !== "all") q.set("topic", filter);
  if (majorOnly) q.set("major_only", "true");
  if (criticalOnly) q.set("critical_only", "true");
  return `/news?${q.toString()}`;
}

/** Dashboard box: only the critical headlines of the last 24 h; the rest is on News. */
export function CriticalNews() {
  const q = useQuery<NewsItem[]>(newsPath("all", false, true), { pollMs: 120_000 });
  const now = useNow(60_000);
  return (
    <Card title="Critical news (24 h)" actions={<Link to="/news">All news →</Link>}>
      <ErrorText error={q.error} />
      {q.data?.length ? (
        <ul className="list news">
          {q.data.map((n) => (
            <li key={n.id} className="major">
              <Badge kind="critical">CRITICAL</Badge> <Badge kind={TOPIC_KIND[n.topic]}>{n.topic}</Badge>{" "}
              <a href={safeLink(n.link)} target="_blank" rel="noopener noreferrer">
                {n.title}
              </a>
              <div className="muted small">
                {n.source} · {ago(n.published_at, now)}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>{q.loading ? "Loading…" : "Nothing critical in the last 24 hours."}</Empty>
      )}
    </Card>
  );
}

/** "in 2h 05m" / "in 4m" / "released 12m ago". */
export function countdown(at: string, now: number): string {
  const m = Math.round((Date.parse(at) - now) / 60_000);
  if (m < 0) return `released ${-m}m ago`;
  if (m === 0) return "now";
  const d = Math.floor(m / 1440);
  const h = Math.floor((m % 1440) / 60);
  if (d) return `in ${d}d ${h}h`;
  return h ? `in ${h}h ${String(m % 60).padStart(2, "0")}m` : `in ${m}m`;
}

function ist(at: string): string {
  return new Date(Date.parse(at) + 330 * 60_000).toISOString().slice(5, 16).replace("T", " ") + " IST";
}

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

/** ForexFactory's calendar for the event's US day (New York time, UTC-5): release details,
 * the actual number once out, history. The free feed carries no per-event links. */
export function ffDayLink(at: string): string {
  const d = new Date(Date.parse(at) - 5 * 3600_000);
  return `https://www.forexfactory.com/calendar?day=${MONTHS[d.getUTCMonth()]}${d.getUTCDate()}.${d.getUTCFullYear()}`;
}

/** The search words for an event: "Core PPI m/m" -> "Core PPI" (drop m/m, y/y, q/q). */
export function eventWords(title: string): string {
  return title.replace(/\b[mqy]\/[mqy]\b/gi, "").replace(/\s+/g, " ").trim();
}

/** Google News for the event: articles on this release, newest first. */
export function eventNewsLink(title: string): string {
  return `https://news.google.com/search?q=${encodeURIComponent(`US ${eventWords(title)} when:2d`)}&hl=en-IN&gl=IN&ceid=IN:en`;
}

/** US macro releases (CPI, FOMC, NFP ...): alerts and pop-ups 30 min / 5 min before and at release. */
export function EconCalendar({ limit = 20 }: { limit?: number }) {
  const q = useQuery<EconEvent[]>("/news/calendar?days=7", { pollMs: 300_000 });
  const now = useNow(30_000);
  const rows = (q.data ?? []).slice(0, limit);
  return (
    <Card title="Economic calendar (US)" actions={limit < 20 ? <Link to="/news">All →</Link> : undefined}>
      <ErrorText error={q.error} />
      {rows.length ? (
        <ul className="list news">
          {rows.map((e) => {
            const soon = Date.parse(e.at) - now < 3600_000 && Date.parse(e.at) > now - 600_000;
            return (
              <li key={e.id} className={soon ? "major" : undefined}>
                <Badge kind={e.impact === "High" ? "critical" : "important"}>{e.impact.toUpperCase()}</Badge> <b>{e.title}</b>{" "}
                <span className={soon ? "" : "muted"}>{countdown(e.at, now)}</span>
                <div className="muted small">
                  {ist(e.at)} · forecast {e.forecast || "–"} · previous {e.previous || "–"} ·{" "}
                  <a href={eventNewsLink(e.title)} target="_blank" rel="noopener noreferrer">
                    News
                  </a>{" "}
                  ·{" "}
                  <a href={ffDayLink(e.at)} target="_blank" rel="noopener noreferrer">
                    Calendar
                  </a>{" "}
                  · <Link to={`/news?q=${encodeURIComponent(eventWords(e.title))}`}>Our headlines</Link>
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <Empty>{q.loading ? "Loading…" : "No key US releases in the next 7 days (refreshed hourly)."}</Empty>
      )}
    </Card>
  );
}

/** Headlines that may move BTC / ETH (engine/agents/news), major ones highlighted. */
/** Headlines whose title or summary has every word of `search` (case-insensitive). */
export function matchNews(items: NewsItem[], search: string): NewsItem[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return items;
  return items.filter((n) => {
    const t = `${n.title} ${n.summary}`.toLowerCase();
    return words.every((w) => t.includes(w));
  });
}

export function MarketNews() {
  const [filter, setFilter] = useState<Filter>("all");
  const [majorOnly, setMajorOnly] = useState(false);
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("q") ?? "");
  const q = useQuery<NewsItem[]>(newsPath(filter, majorOnly), { pollMs: 120_000 });
  const now = useNow(60_000);
  const items = matchNews(q.data ?? [], search);
  return (
    <Card
      title="News: BTC / ETH movers (24 h)"
      actions={
        <>
          <Tabs tabs={TOPICS} value={filter} onChange={setFilter} />
          <label className="small">
            <input type="checkbox" checked={majorOnly} onChange={(e) => setMajorOnly(e.target.checked)} /> Major only
          </label>
          <input aria-label="Search headlines" placeholder="Search, e.g. PPI" value={search} onChange={(e) => setSearch(e.target.value)} />
        </>
      }
    >
      <ErrorText error={q.error} />
      {items.length ? (
        <ul className="list news">
          {items.map((n) => (
            <li key={n.id} className={n.level === "major" ? "major" : undefined}>
              {n.critical ? (
                <Badge kind="critical">CRITICAL</Badge>
              ) : (
                n.level === "major" && <Badge kind="important">MAJOR</Badge>
              )} <Badge kind={TOPIC_KIND[n.topic]}>{n.topic}</Badge>{" "}
              <a href={safeLink(n.link)} target="_blank" rel="noopener noreferrer">
                {n.title}
              </a>
              <div className="muted small">
                {n.source} · {ago(n.published_at, now)} · {n.terms.slice(0, 5).join(", ")}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>
          {q.loading ? (
            "Loading…"
          ) : search ? (
            <>
              No headline about “{search}” in our feeds in the last 24 hours.{" "}
              <a href={eventNewsLink(search)} target="_blank" rel="noopener noreferrer">
                Search Google News →
              </a>
            </>
          ) : (
            "No market-moving headlines in the last 24 hours."
          )}
        </Empty>
      )}
    </Card>
  );
}
