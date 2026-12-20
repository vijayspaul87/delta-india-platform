// Jarvis: the platform's operator (docs/JARVIS.md). One living screen: the core shows what it
// is doing, panels around it show the market, the agents, its thoughts and memory, and the
// feed below shows every trigger, thought, tool call and action as it happens. The owner can
// ask, steer a running thought, ask for the answer now, or cancel. Jarvis places no order except
// in its own book, and only after the owner turned that book live (panel 10).
import { useEffect, useRef, useState } from "react";
import { get, post, put } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { brainLine, type BrainStats } from "../brain";
import {
  answerParts,
  clock,
  budgetPct,
  budgetText,
  circuitText,
  regimeText,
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
  coreLabel,
  coreMood,
  type Mood,
  type Voice,
  bookLine,
  liveLine,
  newestFirst,
  askKey,
  readyLine,
  watchStop,
  type JWatch,
  type JLab,
  labPeriod,
  labPeriods,
  labTitle,
  labTone,
  codeOpen,
  codeStage,
  codeTone,
  codeWaiting,
  jvTab,
  JV_TAB_KEY,
  JV_TABS,
  type JTab,
  type JCode,
  type JCodeChange,
  SETUP_LABEL,
  type JBook,
  type JState,
  type JStep,
  type JTask,
} from "../jarvis";
import { ErrorText, toast } from "../components/ui";
import { askIn, type Command, commandFrom, confirmByVoice, guessCommand, logScreenCommand, parseCommand, runCommand, sayIn, type ScreenFields } from "../commands";
import { JarvisNeural } from "../components/JarvisNeural";
import { langOfText } from "../indic";
import {
  bcpOf,
  canListen,
  canSpeak,
  hasVoice,
  isStopWord,
  JV_LANG_KEY,
  JV_LANGS,
  jvLang,
  listen,
  primeSpeech,
  speak,
  speakable,
  stopSpeaking,
  SILENT_HELP,
  voiceName,
  tooUnsure,
  wakeCommand,
  WAKE_WORD,
  pageActivated,
  type JLang,
} from "../voice";

const NAMES: Record<string, string> = { BTCUSD: "Bitcoin", XAUTUSD: "Gold" };
// The platform's services Jarvis keeps an eye on (green = reporting a heartbeat).
const AGENT_ABOUT: Record<string, string> = {
  market_data: "Streams prices from Delta and stores the candles the charts use",
  risk: "Checks every order against your limits before it can go out",
  execution: "The only one that places orders on Delta (holds the trade key)",
  reconciliation: "Compares positions and orders with Delta and corrects the records",
  strategy_runner: "Runs the strategies (paper or live)",
  alerts: "Sends alerts to Mattermost, push and ntfy",
  setups: "Finds trade setups on the charts (order-book signals, ideas)",
  news: "News, the economic calendar and the big-move alert",
  autopilot: "Trades bitcoin and gold by its playbook (paper until you turn it live)",
  reviewer: "Writes an AI review of each closed trade",
};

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

const TICKS = Array.from({ length: 72 }, (_, i) => i * 5);
const BARS = Array.from({ length: 40 }, (_, i) => i * 9);
const DOTS = [0, 40, 95, 150, 200, 260, 310];

function Core({
  s,
  m,
  level,
  canTalk,
  onTap,
}: {
  s: JState | undefined;
  m: Mood;
  level: number;
  canTalk: boolean;
  onTap: () => void;
}) {
  const pct = s ? budgetPct(s.budget) : 0;
  const arc = 2 * Math.PI * 78;
  return (
    <button
      type="button"
      className={`jv-core jv-${m}`}
      data-testid="jv-core"
      data-mood={m}
      onClick={onTap}
      aria-label={canTalk ? (m === "listening" ? "Stop listening" : m === "speaking" ? "Stop speaking" : "Tap to talk to Jarvis") : `Jarvis is ${m}`}
      style={{ "--lvl": level.toFixed(2) } as React.CSSProperties}
    >
      <svg viewBox="0 0 240 240" aria-hidden="true">
        <defs>
          <radialGradient id="jvOrb" cx="50%" cy="42%" r="60%">
            <stop offset="0%" stopColor="#fff" stopOpacity="0.9" />
            <stop offset="35%" stopColor="currentColor" stopOpacity="0.85" />
            <stop offset="100%" stopColor="currentColor" stopOpacity="0.05" />
          </radialGradient>
          <radialGradient id="jvHalo">
            <stop offset="55%" stopColor="currentColor" stopOpacity="0" />
            <stop offset="75%" stopColor="currentColor" stopOpacity="0.18" />
            <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle cx="120" cy="120" r="118" fill="url(#jvHalo)" className="jv-halo" />
        <g className="jv-ticks">
          {TICKS.map((a) => (
            <line key={a} x1="120" y1={a % 30 === 0 ? 4 : 7} x2="120" y2="12" transform={`rotate(${a} 120 120)`} />
          ))}
        </g>
        <circle cx="120" cy="120" r="100" className="jv-ring jv-r1" />
        <circle cx="120" cy="120" r="89" className="jv-ring jv-r2" />
        <circle
          cx="120"
          cy="120"
          r="78"
          className="jv-ring jv-budget"
          strokeDasharray={`${(arc * pct) / 100} ${arc}`}
          transform="rotate(-90 120 120)"
        >
          <title>Today's AI budget used: {Math.round(pct)}%</title>
        </circle>
        <circle cx="120" cy="120" r="70" className="jv-ring jv-r3" />
        <g className="jv-orbit jv-o1">
          {DOTS.map((a) => (
            <circle key={a} cx="120" cy="56" r={a % 3 ? 1.6 : 2.6} transform={`rotate(${a} 120 120)`} />
          ))}
        </g>
        <g className="jv-orbit jv-o2">
          {DOTS.slice(0, 4).map((a) => (
            <circle key={a} cx="120" cy="40" r="1.3" transform={`rotate(${a + 20} 120 120)`} />
          ))}
        </g>
        <g className="jv-wave">
          {BARS.map((a, i) => (
            <g key={a} transform={`rotate(${a} 120 120)`}>
              <rect x="119" y="62" width="2" height="12" rx="1" style={{ animationDelay: `${(i % 8) * -0.11}s` }} />
            </g>
          ))}
        </g>
        <g className="jv-sweep">
          <path d="M120 120 L120 50 A70 70 0 0 1 169.5 70.5 Z" />
        </g>
        <circle cx="120" cy="120" r="32" fill="url(#jvOrb)" className="jv-orb" />
        <circle cx="120" cy="120" r="10" className="jv-heart" />
      </svg>
      <span className="jv-core-label">
        <b>JARVIS</b>
        <span>{coreLabel(m, canTalk)}</span>
      </span>
    </button>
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

interface ScreenMiss {
  text: string;
  command: string;
  how: "guess" | "model";
  at: string;
}

/** Wordings the free screen-command reader missed: a "Did you mean …?" the owner said yes to,
 * or a sentence the small model read. Each is a candidate to add to the free reader. */
function ScreenMisses() {
  const q = useQuery<{ items: ScreenMiss[] }>("/jarvis/screen-log", { pollMs: 30000 });
  const items = q.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Panel n="14" title="Commands Jarvis had to guess" testid="jv-screen-misses">
      <p className="small muted">These worded screen commands the free reader did not know. Send the list to Claude to teach it (then they cost nothing and need no &ldquo;Did you mean&rdquo;).</p>
      {items.map((m) => (
        <p key={m.at + m.text} className="small">
          &ldquo;{m.text}&rdquo; → {m.command}{" "}
          <span className="muted">
            ({m.how === "model" ? "small model, ~$0.0001" : "you said yes"} · {time(m.at)})
          </span>
        </p>
      ))}
    </Panel>
  );
}

interface Learned {
  id: number;
  key: string;
  tools: string[];
  examples: string[];
  seen: number;
  voice: number;
  uses: number;
  enabled: boolean;
}
/** The free brain: answers learned every night from the AI's answers to your questions. */
function FreeBrain() {
  const q = useQuery<{ items: Learned[]; stats: BrainStats; trained_at: string | null }>("/jarvis/learned", { pollMs: 60000 });
  const act = useAction();
  if (!q.data) return null;
  const { items, stats, trained_at } = q.data;
  return (
    <Panel n="15" title="Questions Jarvis answers free" testid="jv-free-brain">
      <p className="small">{brainLine(stats)}</p>
      <p className="small muted">
        Jarvis answers price, positions, P&amp;L, report card, edge check, odds and more from the app&apos;s data with no AI.
        Every night it also learns from your questions (spoken or typed, any language): a question you asked twice that the AI
        answered from the same data is answered free from then on. Questions with &ldquo;why&rdquo;, &ldquo;should&rdquo; or a plan still go to the AI.
        {trained_at ? ` Last trained ${time(trained_at)}.` : ""}
      </p>
      <button className="small" disabled={act.busy} onClick={() => void act.run(async () => { await post("/jarvis/learned/train"); q.reload(); })}>
        Train now
      </button>
      {items.length === 0 && <p className="small muted">Nothing learned yet: ask your usual questions and it will pick them up.</p>}
      {items.map((l) => (
        <div key={l.id} className="small jv-learned">
          <label className="check">
            <input
              type="checkbox"
              checked={l.enabled}
              onChange={(e) => void act.run(async () => { await put(`/jarvis/learned/${l.id}`, { enabled: e.target.checked }); q.reload(); })}
            />{" "}
            &ldquo;{l.examples[l.examples.length - 1] ?? l.key}&rdquo;
          </label>{" "}
          <span className="muted">
            → {l.tools.join(", ")} · asked {l.seen}× · answered free {l.uses}×
          </span>
        </div>
      ))}
    </Panel>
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
  // newest first: the latest is always at the top, no scrolling to see it
  const shown = newestFirst(only === "all" ? steps : steps.filter((s) => (only === "act" ? s.kind === "act" : s.kind !== "skip")));
  useEffect(() => {
    const el = box.current;
    if (el && el.scrollTop < 80) el.scrollTop = 0;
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

function PaperBook({
  book,
  env,
  busy,
  onMode,
}: {
  book: JBook | undefined;
  env: string | undefined;
  busy: boolean;
  onMode: (mode: "off" | "paper" | "live") => void;
}) {
  const mode = book?.mode ?? "paper";
  const live = book ? liveLine(book) : null;
  return (
    <Panel n="10" title="Its own book" testid="jv-book">
      <p className="small muted">
        Jarvis takes the setups it would stake money on (key levels, pullbacks, patterns) in its own book. It is paper until its record passes
        every readiness check; then it asks you, and only you can turn it live (your code). Live orders go Risk → Execution with small caps,
        on {env === "production" ? "PRODUCTION" : "testnet"}; three live losses in a row put it back to paper by itself.
      </p>
      {!book ? (
        <p className="muted small">Loading…</p>
      ) : (
        <>
          <div className="jv-book-modes" role="group" aria-label="Jarvis's book">
            {(["off", "paper", "live"] as const).map((m) => (
              <button
                key={m}
                className={`btn small ${mode === m ? `on ${m}` : ""}`}
                data-testid={`jv-mode-${m}`}
                disabled={busy || mode === m || (m === "live" && !book.ready)}
                title={m === "live" && !book.ready ? "Its paper record must pass every readiness check first" : undefined}
                onClick={() => onMode(m)}
              >
                {m === "live" ? "Live (real orders)" : m === "paper" ? "Paper" : "Off"}
              </button>
            ))}
            <span className={`jv-book-mode ${mode}`} data-testid="jv-book-mode">
              {mode.toUpperCase()}
            </span>
          </div>
          {live && (
            <p className="small" data-testid="jv-book-live">
              <b className={book.live && book.live.total_r < 0 ? "neg" : "pos"}>{live}</b>
              {book.live && <span className="muted"> · caps ${book.live.risk_usd} a trade, {book.live.max_day} a day</span>}
            </p>
          )}
          {book.live?.demote_reason && mode !== "live" && (
            <p className="small warn">Put back to paper: {book.live.demote_reason}</p>
          )}
          <div className="jv-book-head">
            <b data-testid="jv-book-line">{bookLine(book)}</b>
            <span className={book.ready ? "pos" : "muted"}>{readyLine(book)}</span>
          </div>
          <ul className="jv-checks">
            {book.checks.map((c) => (
              <li key={c.name} className={c.ok ? "ok" : "no"}>
                <span aria-hidden="true">{c.ok ? "✓" : "·"}</span> {c.text}
              </li>
            ))}
          </ul>
          <p className="small">
            <span className="muted">Its second opinions on other bots' trades:</span> {book.verdicts.text}
          </p>
          {book.by_setup.length > 0 && (
            <p className="small">
              <span className="muted">By setup:</span>{" "}
              {book.by_setup.map((b) => `${SETUP_LABEL[b.setup] ?? b.setup} ${b.trades} (${rText(b.total_r)})`).join(" · ")}
            </p>
          )}
          {[...book.open, ...(book.live?.recent ?? []), ...book.recent].map((t) => (
            <div key={t.id} className="jv-book-trade small" title={t.reason ?? ""}>
              <span className={t.side === "buy" ? "pos" : "neg"}>
                {t.mode === "live" && <b className="jv-live-tag">LIVE </b>}
                {t.side === "buy" ? "LONG" : "SHORT"} {NAMES[t.symbol] ?? t.symbol}
              </span>
              <span className="mono">
                @ {fmt(t.entry, 2)} · SL {fmt(t.stop, 2)} · TP {fmt(t.target, 2)}
              </span>
              <span className="muted">{SETUP_LABEL[t.setup ?? ""] ?? t.setup}</span>
              <span className={t.r === null ? "jv-open" : t.r >= 0 ? "pos" : "neg"}>{t.r === null ? "open" : rText(t.r)}</span>
              {t.reason && <span className="jv-book-why muted">{t.reason}</span>}
            </div>
          ))}
        </>
      )}
    </Panel>
  );
}

function Watching({ list }: { list: JWatch[] }) {
  return (
    <Panel n="11" title="Your positions: Jarvis watches" testid="jv-watching">
      <p className="small muted">
        Every position you open by hand (here, on Delta or from TradingView) gets a check from Jarvis, then a heads-up when it has no stop, gets
        close to its stop or to its target. With "Read answers aloud" on, the app says them out loud on any screen.
      </p>
      {list.length === 0 ? (
        <p className="muted small">No positions of yours open.</p>
      ) : (
        list.map((p) => (
          <div key={p.symbol} className="jv-watch small" data-testid="jv-watch">
            <span className={p.long ? "pos" : "neg"}>
              {p.long ? "LONG" : "SHORT"} {NAMES[p.symbol] ?? p.symbol} {p.size}
            </span>
            <span className="mono">
              @ {fmt(p.entry, 2)} · now {fmt(p.price, 2)}
            </span>
            <span className={p.stop === null ? "neg" : "muted"}>{watchStop(p)}</span>
            <span className="muted">{p.target !== null ? `Target ${p.target.toLocaleString("en-US")}` : "no target"}</span>
          </div>
        ))
      )}
    </Panel>
  );
}

function CodeChange({ c, busy, onSend, onMerge, onDrop }: {
  c: JCodeChange;
  busy: boolean;
  onSend: () => void;
  onMerge: (whenFlat: boolean) => void;
  onDrop: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [flat, setFlat] = useState(true);
  const open = codeOpen(c.status);
  return (
    <li className="jv-code" data-testid="jv-code-row">
      <div className="row wrap">
        <b>
          #{c.id} {c.title}
        </b>
        <span className={`small ${codeTone(c.status)}`} data-testid="jv-code-stage">
          {codeStage(c.status)}
        </span>
        {c.issue_url && (
          <a className="small" href={c.issue_url} target="_blank" rel="noreferrer">
            issue #{c.issue}
          </a>
        )}
        {c.pr_url && (
          <a className="small" href={c.pr_url} target="_blank" rel="noreferrer">
            PR #{c.pr}
          </a>
        )}
      </div>
      {c.status === "proposed" && <p className="small">{c.request}</p>}
      {c.message && <p className="small muted">{c.message}</p>}
      {c.status === "ready" && c.files.length > 0 && (
        <ul className="small mono jv-code-files">
          {c.files.slice(0, 12).map((f) => (
            <li key={f.file}>
              {f.file} <span className="pos">+{f.additions}</span> <span className="neg">-{f.deletions}</span>
            </li>
          ))}
        </ul>
      )}
      {open && (
        <div className="row wrap">
          {c.status === "proposed" && (
            <button className="btn small primary" disabled={busy} onClick={onSend} data-testid="jv-code-send">
              Send to Claude
            </button>
          )}
          {c.status === "ready" && (
            <>
              <label className="check small">
                <input type="checkbox" checked={flat} onChange={(e) => setFlat(e.target.checked)} /> deploy when flat
              </label>
              <input
                className="small"
                aria-label="Type DEPLOY"
                placeholder="type DEPLOY"
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
              />
              <button
                className="btn small primary"
                disabled={busy || typed !== "DEPLOY"}
                onClick={() => onMerge(flat)}
                data-testid="jv-code-merge"
              >
                Merge &amp; deploy
              </button>
            </>
          )}
          {["proposed", "sent", "pr", "ready", "ci_failed"].includes(c.status) && (
            <button className="btn small" disabled={busy} onClick={onDrop} data-testid="jv-code-drop">
              {c.status === "proposed" ? "Reject" : "Cancel"}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

function Code({ onWaiting }: { onWaiting?: (n: number) => void }) {
  const q = useQuery<JCode>("/jarvis/code", { pollMs: 10000 });
  const act = useAction();
  const changes = q.data?.changes ?? [];
  const waiting = codeWaiting(changes);
  useEffect(() => onWaiting?.(waiting), [waiting, onWaiting]);
  const live = changes.filter((c) => codeOpen(c.status));
  const done = changes.filter((c) => !codeOpen(c.status)).slice(0, 5);
  const call = (path: string, body: unknown, ok: string) =>
    act.run(async () => {
      await post(path, body);
      toast("ok", ok);
      q.reload();
    });
  const row = (c: JCodeChange) => (
    <CodeChange
      key={c.id}
      c={c}
      busy={act.busy}
      onSend={() => void call(`/jarvis/code/${c.id}/send`, {}, "Sent to Claude Code")}
      onMerge={(whenFlat) =>
        void call(`/jarvis/code/${c.id}/merge`, { confirm: "DEPLOY", when_flat: whenFlat }, "Merged: deploys once CI on main passes")
      }
      onDrop={() => void call(`/jarvis/code/${c.id}/reject`, {}, "Dropped")}
    />
  );
  return (
    <Panel n="13" title="Code changes" testid="jv-code">
      <p className="small muted">
        Ask Jarvis to change the platform ("Jarvis, add …"). You send it to Claude Code, which writes it on GitHub; CI tests it; you merge and deploy
        it. Each step needs your code, and a failed deploy rolls back by itself.
      </p>
      {q.data && !q.data.configured && (
        <p className="small" data-testid="jv-code-setup">
          Not set up yet: add JARVIS_GITHUB_TOKEN and JARVIS_GITHUB_REPO to the server's .env (docs/SERVER_RUNBOOK.md, "Jarvis deploy flow").
          Jarvis can still draft changes.
        </p>
      )}
      <ErrorText error={act.error ?? q.error} />
      {changes.length === 0 ? (
        <p className="muted small">No code changes yet.</p>
      ) : (
        <ul className="jv-code-list">
          {live.map(row)}
          {done.map(row)}
        </ul>
      )}
    </Panel>
  );
}

function Lab() {
  const q = useQuery<JLab>("/jarvis/backtests", { pollMs: 5000 });
  const act = useAction();
  const [source, setSource] = useState("bybit");
  const [days, setDays] = useState(730);
  const lab = q.data;
  const run = lab?.latest ?? null;
  const going = run?.status === "queued" || run?.status === "running";
  const max = lab?.max_days[source] ?? (source === "bybit" ? 1095 : 730);
  const start = () =>
    act.run(async () => {
      const r = await post<{ message: string }>("/jarvis/backtests", { source, days });
      toast("ok", r.message);
      q.reload();
    });
  return (
    <Panel n="12" title="Backtest lab" testid="jv-lab">
      <p className="small muted">
        Every strategy (the bot strategies with their saved settings, the autopilot's setups, FRVP retests, Confluence and the missed-idea strategies, as the bot paper-trades them) on bitcoin and gold, R per trade after
        fees, judged by fixed rules. Or just ask Jarvis: "backtest all strategies". Places no orders.
      </p>
      <p className="small muted" data-testid="jv-lab-pause">
        A strategy the latest run (last 30 days) judges losing in both halves takes no new trades on
        that symbol until a later run says otherwise; its skipped signals are still scored.
      </p>
      <div className="row wrap">
        <select
          aria-label="Lab history"
          value={source}
          onChange={(e) => {
            const s = e.target.value;
            setSource(s);
            setDays(lab?.default_days[s] ?? (s === "bybit" ? 730 : 90));
          }}
        >
          <option value="bybit">Bybit history (years)</option>
          <option value="delta">Delta's candles</option>
        </select>
        <select aria-label="Lab period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {labPeriods(source, max).map((d) => (
            <option key={d} value={d}>
              {labPeriod(d)}
            </option>
          ))}
        </select>
        <button className="btn small primary" disabled={act.busy || going} onClick={() => void start()} data-testid="jv-lab-run">
          {going ? "Running…" : "Backtest everything"}
        </button>
      </div>
      <ErrorText error={act.error ?? q.error} />
      {!run ? (
        <p className="muted small">No backtest yet.</p>
      ) : (
        <div data-testid="jv-lab-run-result">
          <p className="small">
            <b>{labTitle(run)}</b> · {run.status === "done" ? "done" : run.status === "failed" ? "failed" : "running…"}
          </p>
          {run.status === "failed" && <p className="small neg">{run.error}</p>}
          {run.summary && <p className="small">{run.summary}</p>}
          {(run.rows ?? []).length > 0 && (
            <div className="jv-lab-table">
              <table className="small">
                <thead>
                  <tr>
                    <th>Strategy</th>
                    <th>Symbol</th>
                    <th>Verdict</th>
                    <th>Trades</th>
                    <th>R/trade</th>
                    <th>Total</th>
                    <th>Win</th>
                    <th>PF</th>
                    <th>Halves</th>
                  </tr>
                </thead>
                <tbody>
                  {(run.rows ?? []).map((r) => (
                    <tr key={`${r.strategy}-${r.symbol}`} data-testid="jv-lab-row">
                      <td>{r.label}</td>
                      <td>{NAMES[r.symbol] ?? r.symbol}</td>
                      <td className={labTone(r.verdict)}>{r.verdict}</td>
                      <td className="mono">{r.trades}</td>
                      <td className="mono">{rText(r.avg_r)}</td>
                      <td className="mono">{rText(r.total_r)}</td>
                      <td className="mono">{r.win_rate === null ? "-" : `${r.win_rate.toFixed(0)}%`}</td>
                      <td className="mono">{r.pf ?? "-"}</td>
                      <td className="mono">
                        {rText(r.h1)} / {rText(r.h2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}

function BuildList({
  ideas,
  busy,
  onSet,
  onSent,
}: {
  ideas: JIdea[];
  busy: boolean;
  onSet: (i: JIdea, status: "open" | "done" | "dismissed") => void;
  onSent: () => void;
}) {
  const act = useAction();
  const [skip, setSkip] = useState<Set<number>>(new Set());
  const [hidden, setHidden] = useState<JIdea[] | null>(null);
  const picked = ideas.filter((i) => !skip.has(i.id));
  const copy = async () => {
    try {
      const r = await get<{ markdown: string }>("/jarvis/ideas");
      await navigator.clipboard.writeText(r.markdown);
      toast("ok", "Copied: paste it into a Claude Code session");
    } catch {
      toast("error", "Could not copy; run ta jarvis-ideas on the server instead");
    }
  };
  const send = () =>
    act.run(async () => {
      const r = await post<{ id: number; detail: string }>("/jarvis/ideas/send", { ids: picked.map((i) => i.id) });
      toast("ok", `Change #${r.id} drafted from ${picked.length} idea${picked.length > 1 ? "s" : ""}: press Send to Claude in the Code tab`);
      setSkip(new Set());
      onSent();
    });
  const loadHidden = () =>
    act.run(async () => {
      const lists = await Promise.all(
        (["done", "dismissed", "sent"] as const).map((st) => get<{ items: JIdea[] }>(`/jarvis/ideas?status=${st}`)),
      );
      setHidden(lists.flatMap((l) => l.items).sort((x, y) => y.id - x.id));
    });
  const toggle = (id: number) =>
    setSkip((cur) => {
      const n = new Set(cur);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const HID = { done: "marked done", dismissed: "dismissed", sent: "sent to Claude", open: "on the list" } as const;
  return (
    <Panel n="08" title="Build next" testid="jv-ideas">
      {ideas.length === 0 ? (
        <p className="muted small">Jarvis adds ideas here (with evidence) in its evening report. Tick the ones you want and send them to Claude as one change.</p>
      ) : (
        <div className="row wrap">
          <button className="btn small primary" data-testid="jv-ideas-send" disabled={busy || act.busy || picked.length === 0} onClick={() => void send()}>
            Send {picked.length === ideas.length ? "all" : picked.length} to Claude as one change
          </button>
          <button className="btn small" onClick={() => void copy()}>
            Copy for Claude Code
          </button>
        </div>
      )}
      <ErrorText error={act.error} />
      {ideas.map((i) => (
        <div key={i.id} className="jv-idea" data-testid="jv-idea">
          <label className="check">
            <input type="checkbox" data-testid="jv-idea-pick" checked={!skip.has(i.id)} onChange={() => toggle(i.id)} />
            <b>{i.title}</b>
          </label>
          <p className="small">{i.why}</p>
          {i.evidence && <p className="small muted">Evidence: {i.evidence}</p>}
          <div className="jv-prop-act">
            <button className="link" disabled={busy} title="You built it yourself: take it off the list" onClick={() => onSet(i, "done")}>
              I built it
            </button>
            <button className="link" disabled={busy} onClick={() => onSet(i, "dismissed")}>
              Dismiss
            </button>
          </div>
        </div>
      ))}
      {hidden === null ? (
        <button className="link small" data-testid="jv-ideas-hidden" onClick={() => void loadHidden()}>
          Show ideas taken off the list
        </button>
      ) : (
        <div className="jv-ideas-hidden" data-testid="jv-ideas-hidden-list">
          <p className="small muted">Taken off the list{hidden.length ? "" : ": none"}</p>
          {hidden.map((i) => (
            <div key={i.id} className="jv-idea muted small" data-testid="jv-idea-hidden">
              <span>
                {i.title} · {HID[i.status]}
                {i.status === "sent" && i.code_change_id ? ` (change #${i.code_change_id})` : ""}
              </span>{" "}
              {i.status !== "sent" && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => {
                    onSet(i, "open");
                    setHidden((h) => (h ?? []).filter((x) => x.id !== i.id));
                  }}
                >
                  Bring back
                </button>
              )}
            </div>
          ))}
        </div>
      )}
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

/** localStorage.getItem that survives blocked storage (private mode): null then. */
function stored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function JarvisPage() {
  const q = useQuery<JState>("/jarvis", { pollMs: 3000 });
  const s = q.data;
  const [steps, setSteps] = useState<JStep[]>([]);
  const last = useRef(0);
  const [text, setText] = useState("");
  const [steer, setSteer] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const act = useAction();
  const [tab, setTabState] = useState<JTab>(() => jvTab(window.location.hash, stored(JV_TAB_KEY)));
  const [codeCount, setCodeCount] = useState(0);
  const pendingCount = (s?.proposals ?? []).filter((p) => p.status === "pending").length;
  useEffect(() => {
    // a link to another tab (#lab, #code...) while the page is open
    const onHash = () => setTabState(jvTab(window.location.hash, stored(JV_TAB_KEY)));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const setTab = (t: JTab) => {
    setTabState(t);
    localStorage.setItem(JV_TAB_KEY, t);
    history.replaceState(history.state, "", `${window.location.pathname}${window.location.search}#${t}`);
  };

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
  const askJarvis = (asked: string, byVoice: boolean) =>
    act.run(async () => {
      const r = await post<{ id: number; screen?: ScreenFields }>("/jarvis/ask", { text: asked, lang: langOfText(asked), via: byVoice ? "voice" : "text" });
      setText("");
      // Jarvis's small reader turned odd wording into a screen command: run it here
      const sc = r.screen ? commandFrom(r.screen) : null;
      if (sc) {
        runIt(sc, byVoice, asked);
        q.reload();
        return;
      }
      setSel(r.id);
      if (byVoice) {
        voiceTask.current = r.id;
        setVoice("waiting");
      } else toast("ok", "Asked Jarvis: the answer appears here and in the feed");
      q.reload();
    });

  // ---- voice: tap the core (or the mic) to talk; the answer is read aloud when it is ready.
  // Hands-free: after the answer is read, the mic opens again by itself, until "stop" is
  // said, nothing is said, or the core / mic is tapped.
  const [voice, setVoice] = useState<Voice>("idle");
  const [heard, setHeard] = useState("");
  const [level, setLevel] = useState(0);
  const [voiceOn, setVoiceOn] = useState(() => stored("jv-voice") !== "off");
  const [lang, setLangState] = useState<JLang>(() => jvLang(stored(JV_LANG_KEY)));
  const [handsFree, setHandsFree] = useState(() => stored("jv-convo") !== "off");
  const [convo, setConvo] = useState(false);
  const convoRef = useRef(false);
  const voiceTask = useRef<number | null>(null);
  const rec = useRef<{ stop: () => void; abort: () => void } | null>(null);
  const noVoiceSaid = useRef<string | null>(null);
  const talk = canListen();
  const setConvoOn = (on: boolean) => {
    convoRef.current = on;
    setConvo(on);
  };

  useEffect(() => {
    if (voice !== "listening" && voice !== "speaking") return;
    const id = setInterval(() => setLevel((l) => Math.max(0.15, l * 0.82)), 90);
    return () => clearInterval(id);
  }, [voice]);

  // browsers let a page speak (and sometimes listen) only after a click or key press on it since
  // it opened: when always listening starts on its own, the first click anywhere unlocks the voice
  const [activated, setActivated] = useState(() => pageActivated());
  const blockedSaid = useRef(false);
  const onBlocked = () => {
    setActivated(false);
    if (!blockedSaid.current) {
      blockedSaid.current = true;
      toast("error", "The browser blocked Jarvis's voice: click anywhere on the page once, then it speaks.");
    }
  };
  // screen commands ("open BTC 7 minute chart full screen with trendlines", "go to positions")
  // run here at once; anything else is a question for Jarvis
  // what Jarvis says back is in the language of what was said or typed, not the mic's
  const runIt = (c: Command, byVoice: boolean, asked: string) => {
    setText("");
    setGuess(null);
    setConvoOn(false);
    const bl = bcpOf(langOfText(asked));
    toast("ok", sayIn(c, bl));
    runCommand(c, { speakIt: byVoice && voiceOn, lang: bl, onBlocked: () => onBlocked() });
  };
  const doCommand = (asked: string, byVoice: boolean): boolean => {
    const c = parseCommand(asked);
    if (!c) return false;
    runIt(c, byVoice, asked);
    return true;
  };
  // near misses ("is the gold 15 chart there"): ask "Did you mean …?" before running anything
  const [guess, setGuess] = useState<{ c: Command; asked: string } | null>(null);
  const takeGuess = (g: { c: Command; asked: string }, byVoice: boolean) => {
    logScreenCommand(g.asked, g.c, "guess");
    runIt(g.c, byVoice, g.asked);
  };
  const ask = (asked: string = text, byVoice = false) => {
    if (doCommand(asked, byVoice)) return;
    const g = guessCommand(asked);
    if (!g) return void askJarvis(asked, byVoice);
    const pick = { c: g, asked };
    setGuess(pick);
    if (byVoice && voiceOn) {
      setVoice("speaking");
      confirmByVoice(g, {
        lang: bcpOf(langOfText(asked)),
        onBlocked: () => onBlocked(),
        onAnswer: (a) => {
          setVoice("idle");
          if (a === "yes") takeGuess(pick, true);
          else if (a === "no" && s?.on) {
            setGuess(null);
            void askJarvis(asked, true);
          }
        },
      });
    }
  };
  const [again, setAgain] = useState(0);
  const startListening = () => {
    setHeard("");
    let got = false;
    rec.current = listen({
      lang: bcpOf(lang),
      onInterim: (t) => {
        setHeard(t);
        setLevel(1);
      },
      onFinal: (t) => {
        setHeard(t);
        if (isStopWord(t)) {
          setConvoOn(false);
          return;
        }
        if (t.length > 1) {
          got = true;
          void ask(t, true);
        }
      },
      onEnd: () => {
        rec.current = null;
        if (!got) setConvoOn(false); // silence (or "stop") ends a hands-free conversation
        setVoice((v) => (v === "listening" ? "idle" : v));
      },
      onError: (m) => {
        setConvoOn(false);
        if (!m.startsWith("I did not hear")) toast("error", m);
      },
    });
    if (rec.current) setVoice("listening");
    else setConvoOn(false);
  };

  useEffect(() => {
    const id = voiceTask.current;
    const t = id !== null ? s?.tasks.find((x) => x.id === id) : undefined;
    if (!t || t.status === "running" || t.status === "queued") return;
    voiceTask.current = null;
    const said = t.answer ?? t.error ?? "";
    // read aloud in the answer's own language (an English answer in English, whatever the mic is on)
    const rl = langOfText(said);
    const bcp = bcpOf(rl);
    const next = () => {
      setVoice("idle");
      if (convoRef.current) setAgain((n) => n + 1);
    };
    if (voiceOn && said && !hasVoice(bcp) && rl !== "en" && noVoiceSaid.current !== bcp) {
      noVoiceSaid.current = bcp;
      toast("error", `This device has no ${JV_LANGS.find((l) => l.id === rl)?.label} voice to read aloud: the answer is on the screen.`);
    }
    if (voiceOn && said && (rl === "en" || hasVoice(bcp)) && speak(speakable(said), { lang: bcp, onStart: () => setVoice("speaking"), onEnd: next, onWord: () => setLevel(1), onBlocked: () => onBlocked(), onSilent: () => toast("error", SILENT_HELP) })) {
      setVoice("speaking");
    } else next();
  }, [s, voiceOn, lang]);

  // after an answer in a hands-free conversation: open the mic again (from an effect, so it
  // uses this render's language and handlers)
  useEffect(() => {
    if (again > 0 && convoRef.current) startListening();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [again]);

  useEffect(() => () => {
    convoRef.current = false;
    rec.current?.stop();
    stopSpeaking();
  }, []);

  const tapCore = () => {
    if (voice === "speaking" || voice === "listening" || convoRef.current) {
      // a tap ends the conversation (and whatever is speaking or listening)
      setConvoOn(false);
      if (voice === "speaking") {
        stopSpeaking();
        setVoice("idle");
      }
      if (voice === "listening") rec.current?.stop();
      return;
    }
    if (!talk) {
      toast("error", "This browser cannot listen: use Chrome (Android, desktop) or Safari (iPhone), or type below.");
      return;
    }
    if (!s?.on) {
      toast("error", "Jarvis is off: it needs ANTHROPIC_API_KEY on the server.");
      return;
    }
    primeSpeech();
    wakeRec.current?.stop(); // one mic at a time: the wake listener gives way to the tap
    setConvoOn(handsFree);
    startListening();
  };
  const toggleVoiceOn = () => {
    const on = !voiceOn;
    setVoiceOn(on);
    localStorage.setItem("jv-voice", on ? "on" : "off");
    if (!on) {
      stopSpeaking();
      if (voice === "speaking") setVoice("idle");
    }
  };
  const toggleHandsFree = () => {
    const on = !handsFree;
    setHandsFree(on);
    localStorage.setItem("jv-convo", on ? "on" : "off");
    if (!on) setConvoOn(false);
  };
  // ---- always listening: the mic stays open while the page is open; only phrases that start
  // with the wake word ("Monkey") are acted on (a TV or other people are ignored), low-confidence phrases are
  // dropped, and the mic pauses while Jarvis thinks or speaks so it never hears itself.
  const [wake, setWake] = useState(() => stored("jv-wake") === "on");
  const [wakeTick, setWakeTick] = useState(0);
  const [wakeLive, setWakeLive] = useState(false);
  const wakeRec = useRef<{ stop: () => void; abort: () => void } | null>(null);
  const wakeNext = useRef<string | null>(null);
  const wakeFails = useRef(0);
  useEffect(() => {
    const canRun = wake && talk && !!s?.on && voice === "idle" && !convoRef.current && document.visibilityState === "visible";
    if (!canRun) return;
    let alive = true;
    let errored = false;
    wakeNext.current = null;
    wakeRec.current = listen({
      lang: bcpOf(lang),
      continuous: true,
      onFinal: () => undefined, // phrases arrive one by one in onSegment
      onSegment: (t, conf) => {
        if (tooUnsure(conf)) return;
        const cmd = wakeCommand(t);
        if (cmd === null || isStopWord(cmd)) return;
        wakeFails.current = 0;
        setHeard(t);
        wakeNext.current = cmd;
        wakeRec.current?.stop();
      },
      onEnd: () => {
        wakeRec.current = null;
        setWakeLive(false);
        const cmd = wakeNext.current;
        wakeNext.current = null;
        if (cmd !== null) {
          setConvoOn(handsFree);
          if (cmd.length > 1) void ask(cmd, true);
          else startListening(); // just the wake word: listen for the question
          return;
        }
        if (!alive) return;
        // the browser ends listening after a while: open it again (slower after errors)
        const wait = errored ? Math.min(30_000, 2_000 * 2 ** Math.min(wakeFails.current, 4)) : 250;
        setTimeout(() => setWakeTick((n) => n + 1), wait);
      },
      onError: (msg) => {
        if (msg.startsWith("I did not hear")) return; // silence: just listen again
        errored = true;
        wakeFails.current += 1;
        if (msg.startsWith("Microphone blocked") || msg.startsWith("Speech recognition is not allowed") || msg.startsWith("No microphone")) {
          alive = false;
          setWake(false);
          localStorage.setItem("jv-wake", "off");
          toast("error", `${msg} Always listening is off.`);
        }
      },
    });
    setWakeLive(!!wakeRec.current);
    // the browser refused to start (the mic is still held, e.g. by the listener of the page just
    // left): try again, slower each time, instead of staying deaf until a reload
    const retry = wakeRec.current
      ? null
      : setTimeout(() => setWakeTick((n) => n + 1), Math.min(30_000, 1_000 * 2 ** Math.min(wakeFails.current++, 4)));
    return () => {
      alive = false;
      if (retry) clearTimeout(retry);
      if (wakeNext.current === null) wakeRec.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wake, talk, s?.on, voice, convo, lang, wakeTick]);
  useEffect(() => {
    const again = () => setWakeTick((n) => n + 1);
    document.addEventListener("visibilitychange", again);
    return () => document.removeEventListener("visibilitychange", again);
  }, []);
  // keep the screen on while always listening (phones stop the mic when the screen locks)
  useEffect(() => {
    if (!wake) return;
    let lock: { release: () => Promise<void> } | null = null;
    const nav = navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<{ release: () => Promise<void> }> } };
    const get = () => {
      if (document.visibilityState === "visible" && nav.wakeLock) nav.wakeLock.request("screen").then((l) => (lock = l), () => undefined);
    };
    get();
    document.addEventListener("visibilitychange", get);
    return () => {
      document.removeEventListener("visibilitychange", get);
      void lock?.release().catch(() => undefined);
    };
  }, [wake]);
  useEffect(() => {
    if (activated) return;
    const go = () => {
      primeSpeech();
      setActivated(true);
      setWakeTick((n) => n + 1);
    };
    document.addEventListener("pointerdown", go, { once: true, capture: true });
    document.addEventListener("keydown", go, { once: true, capture: true });
    return () => {
      document.removeEventListener("pointerdown", go, { capture: true });
      document.removeEventListener("keydown", go, { capture: true });
    };
  }, [activated]);

  const toggleWake = () => {
    const on = !wake;
    if (on && !s?.on) {
      toast("error", "Jarvis is off: it needs ANTHROPIC_API_KEY on the server.");
      return;
    }
    if (on) primeSpeech(); // this tap lets iPhone read answers aloud later
    setWake(on);
    localStorage.setItem("jv-wake", on ? "on" : "off");
  };

  const setLang = (l: JLang) => {
    setLangState(l);
    localStorage.setItem(JV_LANG_KEY, l);
  };
  const m = coreMood(s, voice);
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
  const setBookMode = (mode: "off" | "paper" | "live") => {
    if (mode === "live" && !window.confirm("Turn Jarvis's book LIVE? It will place real orders (small caps) through Risk -> Execution."))
      return;
    void act.run(async () => {
      await put("/jarvis/book", { mode });
      toast("ok", mode === "live" ? "Jarvis's book is LIVE" : `Jarvis's book: ${mode}`);
      q.reload();
    });
  };
  const setIdea = (i: JIdea, status: "open" | "done" | "dismissed") =>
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
            <span className="muted">{modelName(s.models.fast)} for routine · {modelName(s.models.ask ?? s.models.deep)} for your questions · {modelName(s.models.deep)} for live money and plans</span>
          </div>
        )}
      </div>
      <ErrorText error={q.error} />

      <div className="jv-tabs" role="tablist" aria-label="Jarvis sections" data-testid="jv-tabs">
        {JV_TABS.map((t) => {
          const badge = t.id === "needs" ? pendingCount : t.id === "code" ? codeCount : t.id === "live" && s?.kill ? "!" : 0;
          return (
            <button
              key={t.id}
              role="tab"
              id={`jv-tab-${t.id}`}
              aria-selected={tab === t.id}
              aria-controls={`jv-pane-${t.id}`}
              className={tab === t.id ? "on" : ""}
              onClick={() => setTab(t.id)}
              data-testid={`jv-tab-${t.id}`}
            >
              {t.label}
              {badge ? (
                <span className={`jv-tab-badge ${t.id === "live" ? "danger" : ""}`} data-testid={`jv-tab-badge-${t.id}`}>
                  {badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-live" aria-labelledby="jv-tab-live" hidden={tab !== "live"}>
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
                {(() => {
                  const d = s?.desk?.symbols.find((x) => x.symbol === m.symbol);
                  if (!d) return null;
                  const sc = d.regime.score;
                  return (
                    <div className="jv-desk" data-testid="jv-desk">
                      <span className={`jv-zone jv-zone-${d.regime.zone}`} title={d.regime.parts.map((p) => `${p.name}: ${p.signal}`).join("\n")}>
                        <i style={{ width: `${sc ?? 0}%` }} />
                        {regimeText(d.regime)}
                      </span>
                      <span className={`jv-cb jv-cb-${d.circuit.state}`} title={d.circuit.rules.map((r) => r.detail).join("\n") || "no rule active"}>
                        {circuitText(d.circuit)}
                      </span>
                    </div>
                  );
                })()}
              </div>
            ))}
          </Panel>
          <Panel n="02" title="Agents" testid="jv-agents">
            <div className="jv-agents">
              {(s?.agents ?? []).map((a) => (
                <span
                  key={a.name}
                  className={a.up ? "up" : "down"}
                  title={`${AGENT_ABOUT[a.name] ?? a.name} · ${a.up ? "running" : "not reporting"}`}
                >
                  {a.name.replace("_", " ")}
                </span>
              ))}
            </div>
            {s?.kill && <p className="neg small">Kill switch is ON: new orders are blocked.</p>}
            <p className="small muted" data-testid="jv-wakes">
              The platform's services (hover for what each does). Jarvis is not one of them: it watches them. It wakes on a trade opening
              (second opinion) or losing, a losing streak, danger, a service down, fast moves, a strong key level, a regime change and big
              news; it checks the charts every minute without AI and posts its verdict to Mattermost.
            </p>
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
          <Core s={s} m={m} level={voice === "listening" || voice === "speaking" ? level : 0} canTalk={talk && !!s?.on} onTap={tapCore} />
          {(voice === "listening" || voice === "waiting") && heard && (
            <div className="jv-heard" data-testid="jv-heard">“{heard}”</div>
          )}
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
                    {time(t.created_at)} · {t.model === "none" ? "quick answer from the app's data · no AI · $0" : `${modelName(t.model)} · ${t.rounds} rounds${t.cost_usd ? ` · $${t.cost_usd.toFixed(3)}` : ""}`}
                  </span>
                </button>
              ))}
            </div>
          </Panel>
          <ScreenMisses />
          <FreeBrain />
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
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-activity" aria-labelledby="jv-tab-activity" hidden={tab !== "activity"}>
      <section className="jv-panel jv-neural-panel">
        <header>
          <span className="jv-n">09</span>
          <h3>Neural view: what it is doing</h3>
          <span className="muted small">every step travels the network live · hover a node for what it is</span>
        </header>
        <JarvisNeural s={s} steps={steps} mood={m} />
      </section>
      <Feed steps={steps} onTask={setSel} changes={s?.changes} onUndo={undo} />
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-needs" aria-labelledby="jv-tab-needs" hidden={tab !== "needs"}>
      <div className="jv-row2">
        <NeedsYou proposals={s?.proposals ?? []} changes={s?.changes ?? []} busy={act.busy} onDecide={decide} onUndo={undo} />
        <BuildList
          ideas={s?.ideas ?? []}
          busy={act.busy}
          onSet={setIdea}
          onSent={() => {
            q.reload();
            setTab("code");
          }}
        />
      </div>
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-books" aria-labelledby="jv-tab-books" hidden={tab !== "books"}>
      <div className="jv-row2">
        <PaperBook book={s?.book} env={s?.env} busy={act.busy} onMode={setBookMode} />
        <Watching list={s?.watching ?? []} />
      </div>
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-lab" aria-labelledby="jv-tab-lab" hidden={tab !== "lab"}>
        <Lab />
      </div>

      <div className="jv-pane" role="tabpanel" id="jv-pane-code" aria-labelledby="jv-tab-code" hidden={tab !== "code"}>
        <Code onWaiting={setCodeCount} />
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

      {guess && (
        <div className="jv-guess" data-testid="jv-guess" role="dialog" aria-label="Did you mean">
          <span>
            <b>{askIn(guess.c, bcpOf(langOfText(guess.asked)))}</b>
          </span>
          <button className="primary" data-testid="jv-guess-yes" onClick={() => takeGuess(guess, false)}>
            Yes, open
          </button>
          {s?.on && (
            <button
              data-testid="jv-guess-ask"
              onClick={() => {
                setGuess(null);
                void askJarvis(guess.asked, false);
              }}
            >
              Ask Jarvis instead
            </button>
          )}
          <button className="link" onClick={() => setGuess(null)} aria-label="Dismiss">
            ✕
          </button>
        </div>
      )}

      <div className="jv-ask">
        <textarea
          data-testid="jv-ask"
          rows={2}
          maxLength={2000}
          placeholder="Ask Jarvis… e.g. Why no BTC trades today? (Enter sends)"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (askKey(e.key, e.shiftKey, e.nativeEvent.isComposing || e.keyCode === 229) !== "send") return;
            e.preventDefault(); // Enter sends; Shift+Enter is a new line
            if (text.trim().length > 1 && !act.busy && (s?.on || parseCommand(text) || guessCommand(text))) ask();
          }}
        />
        <div className="jv-ask-btns">
          <button
            className={`jv-mic ${voice === "listening" ? "on" : ""}`}
            data-testid="jv-mic"
            onClick={tapCore}
            aria-label={voice === "listening" ? "Stop listening" : "Talk to Jarvis"}
            title={talk ? "Talk (or tap the core)" : "This browser cannot listen"}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
            </svg>
          </button>
          <button className="primary" disabled={act.busy || text.trim().length < 2 || (!s?.on && !parseCommand(text) && !guessCommand(text))} onClick={() => ask()}>
            Ask
          </button>
        </div>
        <div className="jv-voice-on small muted">
          <label className="inline jv-lang">
            Language{" "}
            <select data-testid="jv-lang" value={lang} onChange={(e) => setLang(e.target.value as JLang)}>
              {JV_LANGS.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.label}
                </option>
              ))}
            </select>
          </label>
          {canSpeak() && (
            <label className="inline">
              <input type="checkbox" data-testid="jv-voice-on" checked={voiceOn} onChange={toggleVoiceOn} /> Read answers aloud
            </label>
          )}
          {canSpeak() && (
            <button
              type="button"
              className="link small"
              data-testid="jv-voice-test"
              title="Say a short line, to check the sound"
              onClick={() => {
                primeSpeech();
                const bcp = bcpOf(lang);
                const name = voiceName(bcp) || "the browser's default voice";
                speak(lang === "hi" ? "नमस्ते, मैं जार्विस हूँ।" : lang === "kn" ? "ನಮಸ್ಕಾರ, ನಾನು ಜಾರ್ವಿಸ್." : "Hello, this is Jarvis. You should hear me now.", {
                  lang: bcp,
                  onStart: () =>
                    toast("ok", `Speaking with ${name}. No sound? Check the computer's volume, its sound output and that this tab isn't muted.`),
                  onSilent: () => toast("error", SILENT_HELP),
                  onBlocked: () => onBlocked(),
                });
              }}
            >
              ▶ Test voice
            </button>
          )}
          {talk && (
            <label className="inline" title="After each answer the mic opens again by itself">
              <input type="checkbox" data-testid="jv-convo" checked={handsFree} onChange={toggleHandsFree} /> Hands-free conversation
            </label>
          )}
          {talk && (
            <label className="inline" title={`The mic stays open while this page is open; only what starts with “${WAKE_WORD}” is acted on`}>
              <input type="checkbox" data-testid="jv-wake" checked={wake} onChange={toggleWake} /> Always listening (say “Jarvis, …”)
            </label>
          )}
          {wake && voiceOn && !activated && (
            <span className="jv-convo-on" data-testid="jv-wake-tap">
              Click anywhere on the page once so Jarvis can speak (the browser needs one click after the page opens)
            </span>
          )}
          {wake && wakeLive && voice === "idle" && activated && (
            <span className="jv-convo-on" data-testid="jv-wake-on">
              Listening for “{WAKE_WORD}”: e.g. “{WAKE_WORD}, why no BTC trades today?”
            </span>
          )}
          {convo && (
            <span className="jv-convo-on" data-testid="jv-convo-on">
              Conversation on: say “stop” or tap the mic to end
            </span>
          )}
        </div>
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
