import { useState } from "react";
import { post } from "../api";
import { ExitScoreboard } from "../components/ExitScoreboard";
import { SelfImprovement } from "../components/SelfImprovement";
import { Badge, Card, Empty, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { modelName } from "../jarvis";
import { strategyLabel } from "../strategyNames";

export interface PaperChange {
  id: number;
  strategy: string;
  name: string;
  ts: string;
  evidence: { title: string; why: string };
  undone: boolean;
  undone_by: string | null;
  can_undo: boolean;
}

export interface Suggestion {
  id: number;
  strategy: string;
  name: string;
  title: string;
  why: string;
  state: string | null;
  expires_at: string;
}

export interface WeeklyReview {
  days: number;
  changes: PaperChange[];
  last_run: { ts: string; status: string; results: { strategy: string; verdict: string; note: string }[] } | null;
  suggestions: Suggestion[];
  to_live: ToLive[];
  models: ModelStatus;
}

/** Paper settings that differ from live, and how far their proof is. */
export interface ToLive {
  strategy: string;
  name: string;
  what: string;
  since: string;
  trades: number;
  need: number;
  avg_r: number | null;
}

export interface ModelStatus {
  tasks: { task: string; model: string }[];
  chain: string[];
  switches: { ts: string; task: string; from_model: string; to_model: string }[];
  check: { ts: string; text: string } | null;
}

const LIVE = ["live", "live_small"];

/** What approving a suggestion does, by the strategy's state now. */
export function approveEffect(s: Pick<Suggestion, "state">): string {
  return s.state && LIVE.includes(s.state)
    ? "This strategy trades live: approving changes real trades and asks for your code."
    : "This strategy is not live now: approving saves the settings it will use when it goes live.";
}

/** Which Claude model each AI task uses, and the weekly check. Shows only: a model is changed in .env. */
function ModelsCard({ m }: { m: ModelStatus }) {
  return (
    <Card title="Claude models">
      <div data-testid="models">
        <p className="muted small">
          Only you change these (.env on the server). If a model is gone, the next one answers:{" "}
          {m.chain.map(modelName).join(", then ")}.
        </p>
        <ul className="small">
          {m.tasks.map((t) => (
            <li key={t.task}>
              {t.task}: <b>{modelName(t.model)}</b>
            </li>
          ))}
        </ul>
        <h4>Switches in the last 30 days</h4>
        {m.switches.length === 0 && <p className="muted small">None: every model answered.</p>}
        <ul className="small">
          {m.switches.map((s) => (
            <li key={`${s.ts}${s.task}`}>
              {time(s.ts)} {s.task}: {modelName(s.from_model)} was gone, {modelName(s.to_model)} answered
            </li>
          ))}
        </ul>
        <h4>Weekly check{m.check ? ` · ${time(m.check.ts)}` : ""}</h4>
        {m.check ? (
          <ul className="small">
            {m.check.text.split("\n").map((l) => (
              <li key={l}>{l.replace(/^- /, "")}</li>
            ))}
          </ul>
        ) : (
          <p className="muted small">Not run yet: Sundays at 01:00 IST.</p>
        )}
      </div>
    </Card>
  );
}

/** Once a week: what the app changed in its paper settings, and what it suggests for live. */
export function Review() {
  const [days, setDays] = useState(7);
  const q = useQuery<WeeklyReview>(`/review/weekly?days=${days}`);
  const a = useAction();
  const d = q.data;
  const undo = (c: PaperChange) =>
    a.run(async () => {
      const r = await post<{ detail: string }>(`/review/paper/${c.id}/undo`);
      toast("ok", r.detail);
      q.reload();
    });
  const decide = (s: Suggestion, how: "approve" | "reject") =>
    a.run(async () => {
      await post(`/jarvis/proposals/${s.id}/${how}`);
      toast("ok", how === "approve" ? `Approved: ${s.title}` : "Rejected");
      q.reload();
    });
  return (
    <>
      <ErrorText error={q.error ?? a.error} />
      <Card title="Suggestions for your live settings">
        <p className="muted small">Nothing here is applied until you approve it.</p>
        <div data-testid="live-suggestions">
          {d && d.suggestions.length === 0 && <Empty>Nothing to decide.</Empty>}
          {d?.suggestions.map((s) => (
            <div key={s.id} className="jv-prop" data-testid="suggestion">
              <b>{s.title}</b>
              <p className="small">{s.why}</p>
              <p className="small muted">{approveEffect(s)}</p>
              <div className="jv-prop-act">
                <button type="button" className="primary" disabled={a.busy} onClick={() => void decide(s, "approve")}>
                  Approve
                </button>
                <button type="button" disabled={a.busy} onClick={() => void decide(s, "reject")}>
                  Reject
                </button>
                <span className="muted small">waits until {time(s.expires_at)}</span>
              </div>
            </div>
          ))}
        </div>
        {d && d.to_live.length > 0 && (
          <div data-testid="to-live">
            <h4>Paper settings on the way to live</h4>
            <p className="muted small">
              A card appears above after {d.to_live[0]?.need} paper trades that make money and a backtest that beats
              your live settings.
            </p>
            <ul className="small">
              {d.to_live.map((t) => (
                <li key={t.strategy}>
                  <b>{t.name}</b>: {t.what}. {t.trades} of {t.need} paper trades since {time(t.since)}
                  {t.avg_r === null ? "" : `, ${t.avg_r > 0 ? "+" : ""}${t.avg_r.toFixed(2)}R each`}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>
      <Card
        title="Paper settings the app changed"
        actions={
          <select aria-label="Review period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </select>
        }
      >
        <p className="muted small">
          Paper trades only. Undo puts the settings from before back; the app does not make that change again for 30
          days.
        </p>
        {d && d.changes.length === 0 && <Empty>No paper changes in this period.</Empty>}
        {d?.changes.map((c) => (
          <div key={c.id} className="jv-prop" data-testid="paper-change">
            <b>{c.evidence.title}</b> <span className="muted small">{time(c.ts)}</span>
            <p className="small">{c.evidence.why}</p>
            <div className="jv-prop-act">
              {c.undone ? (
                <Badge>undone{c.undone_by ? ` by ${c.undone_by.replace(/^user:/, "")}` : ""}</Badge>
              ) : c.can_undo ? (
                <button type="button" disabled={a.busy} onClick={() => void undo(c)}>
                  Undo
                </button>
              ) : (
                <span className="muted small">Changed again since: undo the newer change first.</span>
              )}
            </div>
          </div>
        ))}
        {d && (
          <div data-testid="last-run">
            <h4>Last nightly test{d.last_run ? ` · ${time(d.last_run.ts)}` : ""}</h4>
            {!d.last_run && <p className="muted small">Not run yet: every night at 02:00 IST.</p>}
            {d.last_run?.results.length === 0 && <p className="muted small">No strategy is in the paper state.</p>}
            <ul className="small">
              {d.last_run?.results.map((r) => (
                <li key={r.strategy}>
                  {strategyLabel(r.strategy)}: {r.note || r.verdict}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>
      <SelfImprovement />
      <ExitScoreboard />
      {d && <ModelsCard m={d.models} />}
    </>
  );
}
