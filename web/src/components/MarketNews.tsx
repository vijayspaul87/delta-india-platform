import { useState } from "react";
import type { NewsItem, NewsTopic } from "../api";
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

/** Headlines that may move BTC / ETH (engine/agents/news), major ones highlighted. */
export function MarketNews() {
  const [filter, setFilter] = useState<Filter>("all");
  const [majorOnly, setMajorOnly] = useState(false);
  const q = useQuery<NewsItem[]>(newsPath(filter, majorOnly), { pollMs: 120_000 });
  const now = useNow(60_000);
  return (
    <Card
      title="News: BTC / ETH movers (24 h)"
      actions={
        <>
          <Tabs tabs={TOPICS} value={filter} onChange={setFilter} />
          <label className="small">
            <input type="checkbox" checked={majorOnly} onChange={(e) => setMajorOnly(e.target.checked)} /> Major only
          </label>
        </>
      }
    >
      <ErrorText error={q.error} />
      {q.data?.length ? (
        <ul className="list news">
          {q.data.map((n) => (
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
        <Empty>{q.loading ? "Loading…" : "No market-moving headlines in the last 24 hours."}</Empty>
      )}
    </Card>
  );
}
