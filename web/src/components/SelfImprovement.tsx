import { post, put } from "../api";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { rText } from "../missedIdeas";
import { Badge, Card, ErrorText, toast } from "./ui";

/** GET /review/evolve (engine/analysis/evolve.py). */
export interface Evolve {
  on: boolean;
  note: string;
  bots: {
    strategy: string;
    name: string;
    exits: string[]; // what it changed so far, in words
    trial: {
      what: string;
      phase: "testing" | "watching";
      done: number;
      need: number;
      gain: number | null;
      why: string;
    } | null;
  }[];
  history: { id: number; ts: string; status: string; name: string; what: string; note: string; can_undo: boolean }[];
}

const STATUS: Record<string, [string, string]> = {
  watching: ["info", "in use, watched"],
  good: ["ok", "kept"],
  dropped: ["", "dropped"],
  back: ["", "taken back"],
  undone: ["", "undone by you"],
  stopped: ["", "stopped"],
};

/** What one bot is doing now, in a sentence. */
export function doing(b: Evolve["bots"][number], on: boolean): string {
  if (!on) return "uses its own exits";
  if (!b.trial) return "nothing to test yet";
  const t = b.trial;
  const gain = t.gain === null ? "" : `, ${rText(t.gain)} a trade against the old exits`;
  return `${t.phase === "testing" ? "testing" : "now using"} "${t.what}": ${Math.min(t.done, t.need)} of ${t.need} new trades${gain}`;
}

/** Weekly review: the paper-only self-improvement engine and its switch. */
export function SelfImprovement() {
  const q = useQuery<Evolve>("/review/evolve", { pollMs: 300_000 });
  const a = useAction();
  const b = q.data;
  const flip = () =>
    a.run(async () => {
      await put("/review/evolve", { enabled: !b?.on });
      toast("ok", b?.on ? "Self-improvement is off" : "Self-improvement is on (paper only)");
      q.reload();
    });
  const undo = (id: number) =>
    a.run(async () => {
      const r = await post<{ detail: string }>(`/review/evolve/${id}/undo`);
      toast("ok", r.detail);
      q.reload();
    });
  return (
    <Card
      title="Self-improvement"
      actions={
        b && (
          <button type="button" className={b.on ? "" : "primary"} disabled={a.busy} onClick={() => void flip()}>
            {b.on ? "Turn off" : "Turn on"}
          </button>
        )
      }
    >
      <ErrorText error={q.error ?? a.error} />
      {b && (
        <div data-testid="self-improvement">
          <p>
            <Badge kind={b.on ? "ok" : ""}>{b.on ? "on" : "off"}</Badge> Paper bots only. It tries one exit change at a
            time on new trades, keeps it only if it clearly wins after fees, and takes it back if it stops helping.
          </p>
          <ul className="small">
            {b.bots.map((x) => (
              <li key={x.strategy}>
                <b>{x.name}</b>: {doing(x, b.on)}
                {b.on && x.exits.length > 0 && <span className="muted"> (earned so far: {x.exits.join(", ")})</span>}
              </li>
            ))}
          </ul>
          {b.history.length > 0 && (
            <>
              <h4>What it tried</h4>
              <ul className="small">
                {b.history.map((h) => {
                  const [kind, label] = STATUS[h.status] ?? ["", h.status];
                  return (
                    <li key={h.id} data-testid="evolve-change">
                      <Badge kind={kind}>{label}</Badge> {h.name}: {h.what}{" "}
                      <span className="muted">
                        ({h.note}; {time(h.ts)})
                      </span>{" "}
                      {h.can_undo && (
                        <button type="button" disabled={a.busy} onClick={() => void undo(h.id)}>
                          Undo
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          <p className="muted small">
            It cannot change these: every trade has a stop that only moves toward profit, winners trail, no bigger
            sizes, open trades keep their exits. Live settings, risk limits and the kill switch are out of its reach.
          </p>
        </div>
      )}
    </Card>
  );
}
