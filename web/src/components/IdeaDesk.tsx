import { useState } from "react";
import { post } from "../api";
import { pnlClass, signed, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Badge, Card, Empty, ErrorText, toast } from "./ui";

interface Stats {
  n: number;
  avg_r: number | null;
  total_r: number;
  wins: number;
}

export interface DeskIdea {
  id: number;
  created_at: string;
  symbol: string;
  title: string;
  why: string;
  rules: string;
  status: "failed" | "few" | "waiting" | "paper" | "proven" | "retired";
  note: string;
  paused: boolean;
  open: number;
  paper: Stats;
  luck_paper?: number | null; // 0 to 1: how sure the paper record is not the luckiest of all tried
  test: { older: Stats; exam?: Stats; before?: Stats; older_days: number; exam_days: number };
}

export interface Desk {
  ideas: DeskIdea[];
  run: { created_at: string; status: string; note: string } | null;
  counts: Partial<Record<DeskIdea["status"], number>>;
  tested: number;
  max_paper: number;
  judge_n: number;
  together?: Stats & { not_luck: number | null };
}

const NEED = 95; // % sure before an idea counts as proven (ideadesk.SURE)
const pct = (x: number) => `${Math.floor(x * 100)}%`;

const WORD: Record<DeskIdea["status"], string> = {
  failed: "did not hold",
  few: "too few trades",
  waiting: "passed, waiting",
  paper: "on paper",
  proven: "proven on paper",
  retired: "stopped",
};

const R = ({ s }: { s: Stats }) =>
  s.n ? (
    <>
      <span className={pnlClass(s.avg_r)}>{signed(s.avg_r)}R</span> a trade ({s.n})
    </>
  ) : (
    <>no trades yet</>
  );

function Running({ i, judge, onDone }: { i: DeskIdea; judge: number; onDone: () => void }) {
  const act = useAction();
  const stop = () =>
    act.run(async () => {
      await post(`/bot/desk/${i.id}/stop`);
      toast("ok", `Idea #${i.id} is off paper`);
      onDone();
    });
  return (
    <li data-testid="desk-idea">
      <p>
        <b>
          #{i.id} {i.title}
        </b>{" "}
        <Badge>{i.symbol}</Badge>{" "}
        <Badge kind={i.paused ? undefined : "ok"}>{i.paused ? "paused" : WORD[i.status]}</Badge>
      </p>
      <p className="small">{i.why}</p>
      <p className="small muted">{i.rules}</p>
      <p className="small">
        Paper: <R s={i.paper} />
        {i.open > 0 && " · 1 open"} · {Math.min(i.paper.n, judge)} of {judge} trades to a verdict
        {i.luck_paper != null && ` · ${pct(i.luck_paper)} sure it is not luck (needs ${NEED}%)`}
        <br />
        Older prices: <R s={i.test.older} />
        {i.test.exam && (
          <>
            {" "}
            · last {i.test.exam_days} days: <R s={i.test.exam} />
          </>
        )}
        {i.test.before && (
          <>
            {" "}
            · 2020 to 2023: <R s={i.test.before} />
          </>
        )}
      </p>
      <button className="small" disabled={act.busy} onClick={() => void stop()}>
        Stop this idea
      </button>
      <ErrorText error={act.error} />
    </li>
  );
}

/** Claude's own strategies: written from the charts, tested by code, tried on paper. */
export function IdeaDesk() {
  const q = useQuery<Desk>("/bot/desk", { pollMs: 30_000 });
  const [all, setAll] = useState(false);
  const act = useAction();
  const find = () =>
    act.run(async () => {
      const r = await post<{ detail: string }>("/bot/desk/run");
      toast("ok", r.detail);
      q.reload();
    });
  const d = q.data;
  const busy = d?.run?.status === "queued" || d?.run?.status === "running";
  const on = d?.ideas.filter((i) => ["paper", "proven", "waiting"].includes(i.status)) ?? [];
  const off = d?.ideas.filter((i) => !on.includes(i)) ?? [];
  return (
    <Card
      title="Claude's ideas (paper only)"
      actions={
        <button className="small" disabled={!d || busy || act.busy} onClick={() => void find()}>
          {busy ? "Claude is working…" : "Find new ideas now"}
        </button>
      }
    >
      <ErrorText error={q.error ?? act.error} />
      {d && (
        <div data-testid="idea-desk">
          <p>
            Every night Claude reads the BTC and gold charts and writes new strategies. Code tests each one on past
            prices after fees; the ones that hold are paper traded here.
          </p>
          <p className="small muted">
            {d.tested} tested · {(d.counts.paper ?? 0) + (d.counts.proven ?? 0)} of {d.max_paper} paper places used ·{" "}
            {d.counts.proven ?? 0} proven. Passing on past prices can be luck, so an idea only counts as proven after{" "}
            {d.judge_n} or more paper trades that earn after fees and funding, when we are {NEED}% sure it is not luck. The more
            ideas are tried, the harder that gets.
          </p>
          {d.together && d.together.n > 0 && (
            <p className="small" data-testid="desk-together">
              All ideas together on paper: <R s={d.together} />
              {d.together.not_luck != null && ` · ${pct(d.together.not_luck)} sure it is not luck`}
            </p>
          )}
          {d.run && (
            <p className="small">
              Last session {time(d.run.created_at)}: {busy ? "running now" : d.run.note}
            </p>
          )}
          {on.length === 0 ? (
            <Empty>No idea is on paper yet.</Empty>
          ) : (
            <ul className="plain">
              {on.map((i) => (
                <Running key={i.id} i={i} judge={d.judge_n} onDone={q.reload} />
              ))}
            </ul>
          )}
          {off.length > 0 && (
            <>
              <button className="small" onClick={() => setAll((v) => !v)}>
                {all ? "Hide" : "Show"} the ideas that did not make it ({off.length})
              </button>
              {all && (
                <ul className="small" data-testid="desk-failed">
                  {off.map((i) => (
                    <li key={i.id}>
                      #{i.id} {i.title} ({i.symbol}): <b>{WORD[i.status]}</b>, {i.note}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
