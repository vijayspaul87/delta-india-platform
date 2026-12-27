import { useState } from "react";
import { post } from "../api";
import { ago, pnlClass, signed, time } from "../format";
import { type BotPhase, type Change, dotAt, type Journey, nowLine, type Result, STEPS } from "../botPhase";
import { useAction, useQuery } from "../hooks";
import { Link } from "../router";
import { Badge, Card, ErrorText, NoRows, toast } from "./ui";

const xy = (at: number, r: number) => {
  const a = (at - 0.25) * 2 * Math.PI;
  return [100 + r * Math.cos(a), 100 + r * Math.sin(a)] as const;
};

function Ring({ b }: { b: BotPhase }) {
  const at = dotAt(b);
  const i = STEPS.findIndex(([p]) => p === b.phase);
  const [x0, y0] = xy(i / 4, 62);
  const [x1, y1] = xy(at ?? 0, 62);
  return (
    <svg className={`bj-ring ${b.phase === "off" ? "off" : ""}`} viewBox="0 0 200 200" role="img" aria-label={`${b.name}: ${nowLine(b)}`}>
      <circle cx="100" cy="100" r="62" className="bj-line" />
      {at !== null && at > i / 4 && <path d={`M${x0} ${y0} A62 62 0 0 1 ${x1} ${y1}`} className="bj-done" />}
      {STEPS.map(([p, word], k) => {
        const [ax, ay] = xy(k / 4, 56);
        const [bx, by] = xy(k / 4, 68);
        const [tx, ty] = xy(k / 4, 76);
        return (
          <g key={p} className={p === b.phase ? "on" : undefined}>
            <line x1={ax} y1={ay} x2={bx} y2={by} className="bj-tick" />
            <text
              x={k === 1 ? tx - 4 : k === 3 ? tx + 4 : tx}
              y={k === 0 ? ty - 4 : k === 2 ? ty + 14 : ty - 12}
              textAnchor={k === 1 ? "start" : k === 3 ? "end" : "middle"}
            >
              {word}
            </text>
          </g>
        );
      })}
      {at !== null && <circle cx={x1} cy={y1} r="7" className="bj-dot" />}
    </svg>
  );
}

const Res = ({ v }: { v: Result }) => (
  <>
    {v.trades} {v.trades === 1 ? "trade" : "trades"}
    {v.avg_r !== null && (
      <>
        , <span className={pnlClass(v.avg_r)}>{signed(v.avg_r)}R</span> each
      </>
    )}
  </>
);

const HELPED = {
  better: ["ok", "better since"],
  worse: ["critical", "worse since"],
  same: [undefined, "no real difference"],
  early: [undefined, "too early to say"],
} as const;

function History({ b, onUndo, busy }: { b: BotPhase; onUndo: (c: Change) => void; busy: boolean }) {
  if (!b.history.length)
    return <p className="muted small">Nothing has been changed on this bot in the last year.</p>;
  return (
    <ul className="bj-history">
      {b.history.map((c) => (
        <li key={`${c.ts}${c.title}`} data-testid="bj-change">
          <div>
            <b>{c.title}</b> {c.scope && <Badge kind={c.scope === "live" ? "critical" : undefined}>{c.scope}</Badge>}{" "}
            <span className="muted small">
              {time(c.ts)} · by {c.who}
            </span>
          </div>
          {c.why && <p className="small muted">{c.why}</p>}
          {c.before && c.since && c.helped && (
            <p className="small">
              Before: <Res v={c.before} />. Since: <Res v={c.since} />.{" "}
              <Badge kind={HELPED[c.helped][0]}>{HELPED[c.helped][1]}</Badge>
            </p>
          )}
          {c.undone && <Badge>undone{c.undone_by ? ` by ${c.undone_by}` : ""}</Badge>}
          {c.can_undo && (
            <button type="button" className="small" disabled={busy} onClick={() => onUndo(c)}>
              Undo
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

function Bot({ b, reload }: { b: BotPhase; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const act = useAction();
  const undo = (c: Change) =>
    void act.run(async () => {
      const r = await post<{ detail: string }>(`/review/paper/${c.log_id}/undo`);
      toast("ok", r.detail);
      reload();
    });
  return (
    <section className="bj-bot" data-testid={`bj-${b.strategy}`}>
      <h4>
        {b.name} {b.live && <Badge kind="critical">LIVE</Badge>}
      </h4>
      <Ring b={b} />
      <p className="bj-now">
        <b>{nowLine(b)}</b>
        {b.card && (
          <>
            {" "}
            <Link to="/review">Decide →</Link>
          </>
        )}
      </p>
      <dl className="small">
        <dt>Trade</dt>
        <dd>
          <Res v={b.paper} />
        </dd>
        <dt>Check</dt>
        <dd>
          {!b.tuned
            ? "Not in the nightly test: self-improvement tries its exits when you switch it on (Weekly review)"
            : b.phase === "off"
              ? "Not tested while it is switched off"
              : b.last_check
              ? `${ago(b.last_check.ts)}: ${b.last_check.note || b.last_check.verdict}`
              : "Not run yet: every night at 02:00 IST"}
        </dd>
        <dt>Improve</dt>
        <dd>
          {b.changes
            ? `${b.changes} paper ${b.changes === 1 ? "change" : "changes"}, last ${time(b.last_change)}`
            : "No paper change yet"}
        </dd>
        <dt>Prove</dt>
        <dd>
          {b.proof ? (
            <>
              {b.proof.what}: {b.proof.trades} of {b.proof.need} trades
              {b.proof.avg_r !== null && `, ${signed(b.proof.avg_r)}R each`}
            </>
          ) : (
            "Nothing to prove: paper and live settings are the same"
          )}
        </dd>
      </dl>
      <button type="button" className="small" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? "Hide" : "Show"} what was done ({b.history.length})
      </button>
      <ErrorText error={act.error} />
      {open && <History b={b} onUndo={undo} busy={act.busy} />}
    </section>
  );
}

const n = (v: number, one: string, many: string) => `${v} ${v === 1 ? one : many}`;

/** The loop every bot runs in (trade, check, improve, prove), where each one is now, and all that
 * was done to its settings with whether it helped. */
export function BotJourney() {
  const q = useQuery<Journey>("/bot/journey", { pollMs: 60_000 });
  const d = q.data;
  const off = d?.bots.filter((b) => b.phase === "off") ?? [];
  return (
    <Card title="Where each bot is" actions={<Link to="/review">Weekly review →</Link>}>
      {!d && (
        <NoRows q={q} what="the bots">
          No bots.
        </NoRows>
      )}
      {d && (
        <div data-testid="bot-journey">
          <p>
            Last 30 days: <b>{n(d.nights_30d, "nightly test", "nightly tests")}</b>,{" "}
            <b>{n(d.tuned_30d, "paper setting changed", "paper settings changed")}</b> by the app,{" "}
            <b>{n(d.by_hand_30d, "change", "changes")}</b> saved or approved by you ({d.live_30d} live).
          </p>
          <p className="muted small">
            Paper settings change by themselves when a night's test finds something better. Live settings change only when
            you approve. A change is called better or worse after {d.enough} trades before and {d.enough} since.
          </p>
          {off.length > 0 && (
            <p className="bj-off" data-testid="bj-off">
              Switched off: {off.map((b) => b.name).join(", ")}. A bot that is off makes no paper trades and is not tested
              at night, so its settings don't improve. Turn it on (Paper) in the Strategies tab.
            </p>
          )}
          <div className="bj-bots">
            {d.bots.map((b) => (
              <Bot key={b.strategy} b={b} reload={q.reload} />
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}
