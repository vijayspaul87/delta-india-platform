// Jarvis: the platform's operator (docs/JARVIS.md). One living screen: the core shows what it
// is doing, panels around it show the market, the agents, its thoughts and memory, and the
// feed below shows every trigger, thought, tool call and action as it happens. The owner can
// ask, steer a running thought, ask for the answer now, or cancel. Jarvis never places orders.
import { useEffect, useRef, useState } from "react";
import { get, post } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import {
  answerParts,
  clock,
  budgetPct,
  budgetText,
  evidence,
  istTime,
  KIND_LABEL,
  mergeSteps,
  modelName,
  mood,
  moodText,
  rText,
  approveText,
  proposalState,
  undoable,
  type JChange,
  type JIdea,
  type JProposal,
  type JState,
  type JStep,
  type JTask,
} from "../jarvis";
import { ErrorText, toast } from "../components/ui";

const NAMES: Record<string, string> = { BTCUSD: "Bitcoin", XAUTUSD: "Gold" };

function Answer({ text }: { text: string }) {
  return (
    <div className="jv-answer">
      {answerParts(text).map((line, i) => (
        <p key={i}>
          {line.map((p, j) => (p.bold ? <strong key={j}>{p.text}</strong> : <span key={j}>{p.text}</span>))}
        </p>
      ))}
    </div>
  );
}

function Core({ s }: { s: JState | undefined }) {
  const m = mood(s);
  return (
    <div className={`jv-core jv-${m}`} data-testid="jv-core" data-mood={m}>
      <svg viewBox="0 0 200 200" role="img" aria-label={`Jarvis is ${m}`}>
        <defs>
          <radialGradient id="jvGlow">
            <stop offset="0%" stopColor="currentColor" stopOpacity="0.55" />
            <stop offset="70%" stopColor="currentColor" stopOpacity="0.08" />
            <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle cx="100" cy="100" r="96" className="jv-ring jv-ticks" />
        <circle cx="100" cy="100" r="84" className="jv-ring jv-r1" />
        <circle cx="100" cy="100" r="70" className="jv-ring jv-r2" />
        <circle cx="100" cy="100" r="56" className="jv-ring jv-r3" />
        <g className="jv-sweep">
          <path d="M100 100 L100 30 A70 70 0 0 1 149.5 50.5 Z" />
        </g>
        <circle cx="100" cy="100" r="44" fill="url(#jvGlow)" />
        <circle cx="100" cy="100" r="22" className="jv-heart" />
      </svg>
      <div className="jv-core-label">
        <b>JARVIS</b>
        <span>{m === "off" ? "offline" : m}</span>
      </div>
    </div>
  );
}

function Panel({ n, title, children, testid }: { n: string; title: string; children: React.ReactNode; testid?: string }) {
  return (
    <section className="jv-panel" data-testid={testid}>
      <header>
        <span className="jv-n">{n}</span>
        <h3>{title}</h3>
      </header>
      {children}
    </section>
  );
}

function stepDetail(s: JStep): string | null {
  const d = s.detail;
  if (!d) return null;
  if (typeof d.result === "string") {
    const inp = d.input ? JSON.stringify(d.input) : "{}";
    return `${String(d.tool)} ${inp}  [${String(d.tier)}]\n\n${d.result}`;
  }
  if (typeof d.text === "string") return d.text;
  return JSON.stringify(d, null, 2);
}

function Feed({
  steps,
  onTask,
  changes,
  onUndo,
}: {
  steps: JStep[];
  onTask: (id: number) => void;
  changes: JChange[] | undefined;
  onUndo: (c: JChange) => void;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const [only, setOnly] = useState<string>("all");
  const box = useRef<HTMLDivElement>(null);
  const shown = only === "all" ? steps : steps.filter((s) => (only === "act" ? s.kind === "act" : s.kind !== "skip"));
  useEffect(() => {
    const el = box.current;
    if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80) el.scrollTop = el.scrollHeight;
  }, [shown.length]);
  return (
    <Panel n="06" title="Behind the scenes (live)" testid="jv-feed">
      <div className="jv-filter">
        {[["all", "Everything"], ["work", "Hide skips"], ["act", "Actions only"]].map(([k, t]) => (
          <button key={k} className={only === k ? "on" : ""} onClick={() => setOnly(k as string)}>
            {t}
          </button>
        ))}
      </div>
      <div className="jv-feed" ref={box}>
        {shown.length === 0 && <p className="muted small">Nothing yet. Jarvis wakes on trades, losses, big moves, major news and agent problems, or when you ask.</p>}
        {shown.map((s) => {
          const d = open === s.id ? stepDetail(s) : null;
          return (
            <div key={s.id} className={`jv-step jv-k-${s.kind}`}>
              <button className="jv-step-row" onClick={() => setOpen(open === s.id ? null : s.id)}>
                <span className="jv-ts" title={time(s.ts)}>{clock(s.ts)}</span>
                <span className="jv-kind">{KIND_LABEL[s.kind]}</span>
                <span className="jv-title">{s.title}</span>
                {s.cost_usd ? <span className="jv-cost">${s.cost_usd.toFixed(3)}</span> : null}
              </button>
              {(() => {
                const c = undoable(s, changes);
                return c ? (
                  <button className="link jv-undo" data-testid="jv-feed-undo" onClick={() => onUndo(c)}>
                    undo
                  </button>
                ) : null;
              })()}
              {d && (
                <div className="jv-detail">
                  <pre>{d}</pre>
                  {s.task_id && (
                    <button className="link" onClick={() => onTask(s.task_id as number)}>
                      Open thought #{s.task_id}
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Panel>
  );
}

function NeedsYou({
  proposals,
  changes,
  busy,
  onDecide,
  onUndo,
}: {
  proposals: JProposal[];
  changes: JChange[];
  busy: boolean;
  onDecide: (p: JProposal, how: "approve" | "reject") => void;
  onUndo: (c: JChange) => void;
}) {
  const pending = proposals.filter((p) => p.status === "pending");
  const done = proposals.filter((p) => p.status !== "pending").slice(0, 3);
  return (
    <Panel n="07" title={`Needs you${pending.length ? ` (${pending.length})` : ""}`} testid="jv-needs">
      {pending.length === 0 && <p className="muted small">Nothing to decide. Jarvis asks here (and in Mattermost) before going live or adding live risk.</p>}
      {pending.map((p) => (
        <div key={p.id} className="jv-prop" data-testid="jv-proposal">
          <b>{p.title}</b>
          <p className="small">{p.why}</p>
          {p.evidence && <p className="small muted">Evidence: {p.evidence}</p>}
          <div className="jv-prop-act">
            <button className="btn primary" disabled={busy} onClick={() => onDecide(p, "approve")}>
              {approveText(p)}
            </button>
            <button className="btn" disabled={busy} onClick={() => onDecide(p, "reject")}>
              Reject
            </button>
            <span className="muted small">{proposalState(p)}</span>
          </div>
        </div>
      ))}
      {done.map((p) => (
        <p key={p.id} className="small muted">
          #{p.id} {p.title}: {proposalState(p)}
        </p>
      ))}
      <h4 className="jv-sub">What Jarvis changed</h4>
      {changes.length === 0 && <p className="muted small">No changes yet.</p>}
      {changes.map((c) => (
        <div key={c.id} className="jv-change small" data-testid="jv-change">
          <span className="jv-ts">{clock(c.ts)}</span>
          <span className={c.undone_at ? "jv-undone" : ""}>{c.summary}</span>
          {c.undone_at ? (
            <span className="muted">undone</span>
          ) : (
            <button className="link" disabled={busy} onClick={() => onUndo(c)}>
              Undo
            </button>
          )}
        </div>
      ))}
    </Panel>
  );
}

function BuildList({ ideas, busy, onSet }: { ideas: JIdea[]; busy: boolean; onSet: (i: JIdea, status: "done" | "dismissed") => void }) {
  const copy = async () => {
    try {
      const r = await get<{ markdown: string }>("/jarvis/ideas");
      await navigator.clipboard.writeText(r.markdown);
      toast("ok", "Copied: paste it into a Claude Code session");
    } catch {
      toast("error", "Could not copy; run ta jarvis-ideas on the server instead");
    }
  };
  return (
    <Panel n="08" title="Build next" testid="jv-ideas">
      {ideas.length === 0 ? (
        <p className="muted small">Jarvis adds ideas here (with evidence) in its evening report, for your next Claude Code session.</p>
      ) : (
        <button className="btn small" onClick={() => void copy()}>
          Copy for Claude Code
        </button>
      )}
      {ideas.map((i) => (
        <div key={i.id} className="jv-idea" data-testid="jv-idea">
          <b>{i.title}</b>
          <p className="small">{i.why}</p>
          {i.evidence && <p className="small muted">Evidence: {i.evidence}</p>}
          <div className="jv-prop-act">
            <button className="link" disabled={busy} onClick={() => onSet(i, "done")}>
              Built it
            </button>
            <button className="link" disabled={busy} onClick={() => onSet(i, "dismissed")}>
              Dismiss
            </button>
          </div>
        </div>
      ))}
    </Panel>
  );
}

const STATUS: Record<JTask["status"], string> = {
  queued: "waiting",
  running: "thinking",
  done: "done",
  failed: "failed",
  cancelled: "cancelled",
};

export function JarvisPage() {
  const q = useQuery<JState>("/jarvis", { pollMs: 3000 });
  const s = q.data;
  const [steps, setSteps] = useState<JStep[]>([]);
  const last = useRef(0);
  const [text, setText] = useState("");
  const [steer, setSteer] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const act = useAction();

  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const r = await get<{ items: JStep[]; last: number }>(`/jarvis/steps?after=${last.current}`);
        if (!stop && r.items.length) {
          last.current = r.last;
          setSteps((old) => mergeSteps(old, r.items));
        }
      } catch {
        /* the next tick tries again */
      }
    };
    void tick();
    const id = setInterval(() => void tick(), 2000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, []);

  const running = s?.tasks.find((t) => t.status === "running" || t.status === "queued");
  const picked = s?.tasks.find((t) => t.id === sel) ?? null;
  const ask = () =>
    act.run(async () => {
      const r = await post<{ id: number }>("/jarvis/ask", { text });
      setText("");
      setSel(r.id);
      toast("ok", "Asked Jarvis: the answer appears here and in the feed");
      q.reload();
    });
  const control = (id: number, what: "steer" | "finish" | "cancel") =>
    act.run(async () => {
      await post(`/jarvis/tasks/${id}/${what}`, what === "steer" ? { text: steer } : undefined);
      if (what === "steer") setSteer("");
      q.reload();
    });

  const undo = (c: JChange) =>
    act.run(async () => {
      await post(`/jarvis/changes/${c.id}/undo`);
      toast("ok", `Undone: ${c.summary}`);
      q.reload();
    });
  const decide = (p: JProposal, how: "approve" | "reject") =>
    act.run(async () => {
      await post(`/jarvis/proposals/${p.id}/${how}`);
      toast("ok", how === "approve" ? `Approved: ${p.title}` : "Rejected");
      q.reload();
    });
  const setIdea = (i: JIdea, status: "done" | "dismissed") =>
    act.run(async () => {
      await post(`/jarvis/ideas/${i.id}`, { status });
      q.reload();
    });

  return (
    <div className="jv" data-testid="jarvis">
      <div className="jv-top">
        <div className="jv-brand">
          <span className={`jv-dot jv-${mood(s)}`} />
          <b>JARVIS</b>
          <span className="jv-state" data-testid="jv-state">{moodText(s)}</span>
        </div>
        {s && (
          <div className="jv-stats">
            <span>today: {s.today.thoughts} thoughts · {s.today.actions} actions</span>
            <span className="jv-budget" title="Today's AI spend (JARVIS_DAILY_USD)">
              <i style={{ width: `${budgetPct(s.budget)}%` }} />
              {budgetText(s.budget)}
            </span>
            <span className="muted">{modelName(s.models.fast)} for routine · {modelName(s.models.deep)} for you and live money</span>
          </div>
        )}
      </div>
      <ErrorText error={q.error} />

      <div className="jv-grid">
        <div className="jv-col">
          <Panel n="01" title="Market & books" testid="jv-market">
            {(s?.market ?? []).map((m) => (
              <div key={m.symbol} className="jv-row">
                <span>
                  <b>{NAMES[m.symbol] ?? m.symbol}</b> <span className="muted small">{m.symbol}</span>
                </span>
                <span className="mono">{m.price !== null ? fmt(m.price, 2) : "-"}</span>
                <span className="small">
                  {m.book ? m.book.toUpperCase() : "-"}
                  {m.paused ? " · paused" : ""} · today {rText(m.today_r)}
                  {m.open ? ` · ${m.open} open` : ""}
                </span>
              </div>
            ))}
          </Panel>
          <Panel n="02" title="Agents" testid="jv-agents">
            <div className="jv-agents">
              {(s?.agents ?? []).map((a) => (
                <span key={a.name} className={a.up ? "up" : "down"} title={a.up ? "running" : "not reporting"}>
                  {a.name.replace("_", " ")}
                </span>
              ))}
            </div>
            {s?.kill && <p className="neg small">Kill switch is ON: new orders are blocked.</p>}
          </Panel>
          <Panel n="03" title="What it may do" testid="jv-tools">
            <p className="small muted">
              Reads everything; takes risk away (pause, hold a setup, kill switch); tunes paper books (undo below); asks you before going live
              or adding live risk. Never orders.
            </p>
            <div className="jv-tools">
              {(s?.tools ?? []).map((t) => (
                <span key={t.name} className={`jv-tier-${t.tier}`} title={t.about}>
                  {t.name}
                </span>
              ))}
            </div>
          </Panel>
        </div>

        <div className="jv-center">
          <Core s={s} />
          <div className="jv-now">{s?.now?.title ? <>#{s.now.task} {s.now.title}{s.now.round ? ` · round ${s.now.round}` : ""}</> : "Waiting for something worth a thought"}</div>
        </div>

        <div className="jv-col">
          <Panel n="04" title="Thoughts" testid="jv-tasks">
            {!s?.tasks.length && <p className="muted small">No thoughts yet.</p>}
            <div className="jv-tasks">
              {(s?.tasks ?? []).map((t) => (
                <button key={t.id} className={`jv-task ${sel === t.id ? "sel" : ""}`} onClick={() => setSel(sel === t.id ? null : t.id)}>
                  <span className={`jv-st jv-st-${t.status}`}>{STATUS[t.status]}</span>
                  <span className="jv-task-title">{t.title}</span>
                  <span className="muted small">
                    {time(t.created_at)} · {modelName(t.model)} · {t.rounds} rounds{t.cost_usd ? ` · $${t.cost_usd.toFixed(3)}` : ""}
                  </span>
                </button>
              ))}
            </div>
          </Panel>
          <Panel n="05" title="Memory" testid="jv-memory">
            <div className="small muted">
              {["rule", "pattern", "mistake", "note", "fact"].map((k) => `${s?.memory.counts[k] ?? 0} ${k}s`).join(" · ")}
            </div>
            {(s?.memory.latest ?? []).map((m) => (
              <p key={m.id} className="jv-mem small">
                <span className="jv-mem-kind">{m.kind}</span> {m.symbol ? `${m.symbol}: ` : ""}
                {m.text}
                {m.confidence !== null && <span className="muted"> ({Math.round(m.confidence * 100)}%)</span>}
                {m.check && (
                  <span className="jv-mem-check muted" data-testid="jv-mem-check">
                    {" "}· test: {m.check} · {evidence(m, s?.schedule?.promote.trades)}
                  </span>
                )}
              </p>
            ))}
            {s?.schedule && (
              <p className="small muted" data-testid="jv-schedule">
                Morning plan {istTime(s.schedule.plan_utc)} · evening report {istTime(s.schedule.report_utc)} (both
                posted to Mattermost) · patterns are checked every night and become rules at{" "}
                {Math.round(s.schedule.promote.confidence * 100)}% over {s.schedule.promote.trades}+ trades
              </p>
            )}
          </Panel>
        </div>
      </div>

      <div className="jv-row2">
        <NeedsYou proposals={s?.proposals ?? []} changes={s?.changes ?? []} busy={act.busy} onDecide={decide} onUndo={undo} />
        <BuildList ideas={s?.ideas ?? []} busy={act.busy} onSet={setIdea} />
      </div>

      {picked && (
        <section className="jv-panel jv-picked" data-testid="jv-picked">
          <header>
            <span className="jv-n">#{picked.id}</span>
            <h3>{picked.title}</h3>
            <button className="link" onClick={() => setSel(null)}>close</button>
          </header>
          {picked.answer ? <Answer text={picked.answer} /> : picked.error ? <p className="neg">{picked.error}</p> : <p className="muted">Still thinking… watch the feed below.</p>}
        </section>
      )}

      <Feed steps={steps} onTask={setSel} changes={s?.changes} onUndo={undo} />

      <div className="jv-ask">
        <textarea
          data-testid="jv-ask"
          rows={2}
          maxLength={2000}
          placeholder="Ask Jarvis… e.g. Why did the BTC autopilot lose today? Should gold stay paused?"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim().length > 1) void ask();
          }}
        />
        <button className="primary" disabled={act.busy || text.trim().length < 2 || !s?.on} onClick={() => void ask()}>
          Ask
        </button>
        {running && (
          <div className="jv-steer">
            <span className="small muted">#{running.id} {STATUS[running.status]}:</span>
            <input placeholder="Steer it (a note for its next round)" value={steer} maxLength={1000} onChange={(e) => setSteer(e.target.value)} />
            <button disabled={act.busy || steer.trim().length < 2} onClick={() => void control(running.id, "steer")}>Steer</button>
            <button disabled={act.busy} onClick={() => void control(running.id, "finish")}>Write it up now</button>
            <button className="danger" disabled={act.busy} onClick={() => void control(running.id, "cancel")}>Cancel</button>
          </div>
        )}
        <ErrorText error={act.error} />
      </div>
    </div>
  );
}
