// AI trade analysis in the journal: the review written when a trade opened and when it
// closed, questions asked about it, and (Journal -> Analysis) the digest of what to change.
// Read-only analysis: nothing here places or changes an order.
import { useState } from "react";
import { post, type Dec } from "../api";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

export interface Review {
  id: number;
  trade_key: string | null;
  mode: string | null;
  strategy: string | null;
  symbol: string;
  side: string | null;
  phase: "open" | "close" | "question";
  question: string | null;
  grade: "A" | "B" | "C" | "D" | null;
  verdict: string | null;
  analysis: string;
  improve: string | null;
  tags: string[];
  r: Dec;
  by: string;
  at: string;
}

interface Digest {
  id: number;
  at: string;
  days: number;
  trades: number;
  text: string;
  changes: { summary?: string; keep?: string; changes?: { what: string; why: string; where: string }[] };
}

interface Feed {
  ai_on: boolean;
  digests: Digest[];
  tally: {
    days: number;
    trades: number;
    grades: Record<string, number>;
    tags: { tag: string; n: number; r: number }[];
  };
  recent: Review[];
}

export const PHASE_LABEL: Record<Review["phase"], string> = {
  open: "At entry",
  close: "At exit",
  question: "Question",
};

/** Badge colour per grade. */
export function gradeKind(g: Review["grade"]): "ok" | "info" | "important" | "critical" {
  return g === "A" ? "ok" : g === "B" ? "info" : g === "C" ? "important" : "critical";
}

/** "stop_too_tight" -> "stop too tight". */
export const tagLabel = (t: string) => t.replaceAll("_", " ");

/** Short Mattermost-style markdown as plain lines: bold marks dropped, bullets kept. */
export function plainLines(md: string): string[] {
  return md
    .replaceAll("**", "")
    .split("\n")
    .map((l) => l.trimEnd())
    .filter((l) => l.trim() !== "");
}

function Text({ md }: { md: string }) {
  return (
    <div className="ta-text">
      {plainLines(md).map((l, i) =>
        /^\s*[-*] /.test(l) ? (
          <p key={i} className="ta-bullet">
            • {l.replace(/^\s*[-*] /, "")}
          </p>
        ) : (
          <p key={i}>{l}</p>
        ),
      )}
    </div>
  );
}

function ReviewCard({ r }: { r: Review }) {
  if (r.phase === "question") {
    return (
      <div className="ta-item ta-q" data-testid="ta-question">
        <p className="ta-ask">
          <b>Q:</b> {r.question} <span className="muted small">· {time(r.at)}</span>
        </p>
        <Text md={r.analysis} />
      </div>
    );
  }
  return (
    <div className="ta-item" data-testid={`ta-${r.phase}`}>
      <div className="ta-head">
        <span className="ta-phase">{PHASE_LABEL[r.phase]}</span>
        {r.grade && <Badge kind={gradeKind(r.grade)}>Grade {r.grade}</Badge>}
        <span className="muted small">{time(r.at)}</span>
      </div>
      {r.verdict && <p className="ta-verdict">{r.verdict}</p>}
      <Text md={r.analysis} />
      {r.improve && (
        <p className="ta-improve">
          <b>Improve:</b> {r.improve}
        </p>
      )}
      {r.tags.length > 0 && (
        <div className="tag-row">
          {r.tags.map((t) => (
            <span key={t} className="tag on">
              {tagLabel(t)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** The analysis of one trade (journal key), with "Analyse now" and "Ask about this trade". */
export function TradeAnalysis({ tradeKey }: { tradeKey: string }) {
  const q = useQuery<Record<string, Review[]>>(`/reviews?keys=${encodeURIComponent(tradeKey)}`);
  const items = q.data?.[tradeKey] ?? [];
  const [question, setQuestion] = useState("");
  const a = useAction();
  const analyse = () =>
    a.run(async () => {
      await post(`/reviews/${encodeURIComponent(tradeKey)}/analyze`);
      toast("ok", "Analysis saved to the journal");
      q.reload();
    });
  const ask = () =>
    a.run(async () => {
      await post(`/reviews/${encodeURIComponent(tradeKey)}/ask`, { question });
      setQuestion("");
      q.reload();
    });
  return (
    <div className="trade-analysis" data-testid="trade-analysis" onClick={(e) => e.stopPropagation()}>
      <div className="ta-title">
        <h4>AI analysis</h4>
        <button type="button" className="small" disabled={a.busy} onClick={() => void analyse()}>
          {items.some((r) => r.phase !== "question") ? "Re-analyse" : "Analyse now"}
        </button>
      </div>
      {items.length === 0 && !q.loading && (
        <p className="muted small">
          Not analysed yet: every trade is reviewed when it opens and when it closes (needs the AI
          key on the server).
        </p>
      )}
      {items.map((r) => (
        <ReviewCard key={r.id} r={r} />
      ))}
      <div className="row ta-askrow">
        <input
          aria-label="Ask about this trade"
          placeholder="Ask about this trade… (why did it fail? was the stop right?)"
          value={question}
          maxLength={1000}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && question.trim().length > 1) void ask();
          }}
        />
        <button
          type="button"
          className="primary small"
          disabled={a.busy || question.trim().length < 2}
          onClick={() => void ask()}
        >
          {a.busy ? "Thinking…" : "Ask"}
        </button>
      </div>
      <ErrorText error={a.error} />
    </div>
  );
}

/** Journal -> Analysis: what to improve (digest), the week's tally, ask, the latest analysis. */
export function AnalysisTab() {
  const q = useQuery<Feed>("/reviews/feed?limit=40");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);
  const a = useAction();
  const d = q.data;
  const last = d?.digests[0];
  const digestNow = () =>
    a.run(async () => {
      await post("/reviews/digest");
      toast("ok", "Digest written");
      q.reload();
    });
  const ask = () =>
    a.run(async () => {
      const r = await post<{ answer: string }>("/reviews/ask", { question });
      setAnswer(r.answer);
      setQuestion("");
      q.reload();
    });
  const grades = d ? (["A", "B", "C", "D"] as const).map((g) => [g, d.tally.grades[g] ?? 0] as const) : [];
  return (
    <div className="analysis-tab" data-testid="analysis-tab">
      <Card
        title="What to improve"
        actions={
          <button type="button" className="small" disabled={a.busy} onClick={() => void digestNow()}>
            Write digest now
          </button>
        }
      >
        {d && !d.ai_on && <p className="ta-off">The AI analyst is off: ANTHROPIC_API_KEY is not set on the server.</p>}
        {last ? (
          <div data-testid="digest">
            <p className="muted small">
              {time(last.at)} · last {last.days} days · {last.trades} reviewed trades
            </p>
            {last.changes.summary && <p>{last.changes.summary}</p>}
            <ol className="ta-changes">
              {(last.changes.changes ?? []).map((c) => (
                <li key={c.what}>
                  <b>{c.what}</b> <span className="muted">({c.where})</span>
                  <br />
                  <span className="small">{c.why}</span>
                </li>
              ))}
            </ol>
            {last.changes.keep && (
              <p className="small">
                <b>Keep:</b> {last.changes.keep}
              </p>
            )}
          </div>
        ) : (
          <Empty>No digest yet: it is written every day from the last 7 days of trade reviews.</Empty>
        )}
      </Card>
      <Card title={`Last ${d?.tally.days ?? 7} days of reviews`}>
        {d && d.tally.trades > 0 ? (
          <div className="ta-tally" data-testid="tally">
            <p>
              {d.tally.trades} {d.tally.trades === 1 ? "trade" : "trades"} reviewed ·{" "}
              {grades.map(([g, n]) => (
                <span key={g} className="ta-grade">
                  <Badge kind={gradeKind(g)}>{g}</Badge> {n}{" "}
                </span>
              ))}
            </p>
            <table className="ta-tags">
              <thead>
                <tr>
                  <th>What the reviews found</th>
                  <th className="num">Trades</th>
                  <th className="num">R</th>
                </tr>
              </thead>
              <tbody>
                {d.tally.tags.slice(0, 8).map((t) => (
                  <tr key={t.tag}>
                    <td>{tagLabel(t.tag)}</td>
                    <td className="num">{t.n}</td>
                    <td className={`num ${t.r >= 0 ? "pos" : "neg"}`}>{t.r >= 0 ? `+${t.r}` : t.r}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No reviewed trades in this period yet.</Empty>
        )}
      </Card>
      <Card title="Ask the analyst">
        <div className="row ta-askrow">
          <input
            aria-label="Ask the analyst"
            placeholder="Market, account or strategy question (like /ask)…"
            value={question}
            maxLength={1000}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && question.trim().length > 1) void ask();
            }}
          />
          <button
            type="button"
            className="primary small"
            disabled={a.busy || question.trim().length < 2}
            onClick={() => void ask()}
          >
            {a.busy ? "Thinking…" : "Ask"}
          </button>
        </div>
        <ErrorText error={a.error} />
        {answer && <Text md={answer} />}
        <p className="muted small">Answers here and from Mattermost /ask are kept below.</p>
      </Card>
      <Card title="Latest analysis">
        {d && d.recent.length > 0 ? (
          <ul className="ta-feed" data-testid="analysis-feed">
            {d.recent.map((r) => (
              <li key={r.id}>
                <div className="ta-head">
                  <span className="ta-phase">{PHASE_LABEL[r.phase]}</span>
                  <b>{r.symbol}</b>
                  {r.strategy && <span className="muted small">{r.strategy}</span>}
                  {r.mode && <Badge kind={r.mode === "live" ? "important" : "info"}>{r.mode}</Badge>}
                  {r.grade && <Badge kind={gradeKind(r.grade)}>{r.grade}</Badge>}
                  <span className="muted small">{time(r.at)}</span>
                </div>
                <p className="small">{r.phase === "question" ? `Q: ${r.question}` : r.verdict}</p>
                {r.improve && <p className="small ta-improve">Improve: {r.improve}</p>}
              </li>
            ))}
          </ul>
        ) : (
          <Empty>Nothing analysed yet.</Empty>
        )}
      </Card>
    </div>
  );
}
