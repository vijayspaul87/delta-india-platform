import { pnlClass, signed } from "../format";
import { useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText } from "./ui";

export interface TagRow {
  tag: string;
  label: string;
  n: number;
  others: number;
  avg_r: number | null;
  others_r: number | null;
  verdict: "few" | "worse" | "same";
}

export interface TagBoard {
  days: number;
  trades: number;
  min_group: number;
  tags: TagRow[];
}

const r = (v: number | null) =>
  v === null ? "–" : <span className={pnlClass(v)}>{signed(v)}R</span>;

/** Would a trend or location filter have helped? Trades with and without each entry tag. */
export function EntryTags() {
  const q = useQuery<TagBoard>("/bot/entry-tags?days=90", { pollMs: 300_000 });
  const b = q.data;
  return (
    <Card title="Where the bots enter (90 days)">
      <ErrorText error={q.error} />
      {b && (
        <div data-testid="entry-tags">
          {b.trades === 0 ? (
            <Empty>No closed trade has been checked yet.</Empty>
          ) : (
            <ul className="small">
              {b.tags.map((g) => (
                <li key={g.tag}>
                  <b>{g.label}</b>: {r(g.avg_r)} a trade over {g.n}, the others {r(g.others_r)} over {g.others}{" "}
                  {g.verdict === "worse" ? (
                    <Badge kind="bad">clearly worse</Badge>
                  ) : (
                    <Badge>{g.verdict === "few" ? "too few to judge" : "no clear difference"}</Badge>
                  )}
                </li>
              ))}
            </ul>
          )}
          <p className="small muted">
            All bot and strategy trades, average R after fees. Measured only: nothing is blocked. A tag needs{" "}
            {b.min_group} trades on each side before it is judged.
          </p>
        </div>
      )}
    </Card>
  );
}
