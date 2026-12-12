import { useState } from "react";
import type { NewsItem, NewsTopic } from "../api";
import { ago } from "../format";
import { useNow, useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, Tabs } from "./ui";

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

export function newsPath(filter: Filter, majorOnly: boolean): string {
  const q = new URLSearchParams({ hours: "24", limit: "25" });
  if (filter !== "all") q.set("topic", filter);
  if (majorOnly) q.set("major_only", "true");
  return `/news?${q.toString()}`;
}

/** Headlines that may move BTC / ETH (engine/agents/news), major ones highlighted. */
export function MarketNews() {
  const [filter, setFilter] = useState<Filter>("all");
  const [majorOnly, setMajorOnly] = useState(false);
  const q = useQuery<NewsItem[]>(newsPath(filter, majorOnly), { pollMs: 120_000 });
  const now = useNow(60_000);
  const kind: Record<NewsTopic, string> = { crypto: "info", forex: "", world: "important" };
  return (
    <Card
      title="Market news (BTC / ETH movers, 24 h)"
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
              {n.level === "major" && <Badge kind="critical">MAJOR</Badge>} <Badge kind={kind[n.topic]}>{n.topic}</Badge>{" "}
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
