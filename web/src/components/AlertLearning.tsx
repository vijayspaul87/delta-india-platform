import { headline, kindName, state, type Learning } from "../alertLearning";
import { post } from "../api";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { rText } from "../missedIdeas";
import { Badge, Card, ErrorText, toast } from "./ui";

/** Bot -> Ideas: how often each alert kind was right, and what the app learned from it. */
export function AlertLearning() {
  const q = useQuery<Learning>("/bot/learning", { pollMs: 300_000 });
  const a = useAction();
  const b = q.data;
  const shown = b?.lessons.filter((x) => x.status === "on" || x.status === "testing") ?? [];
  const off = (id: number) =>
    a.run(async () => {
      await post(`/bot/learning/lessons/${id}/off`, {});
      toast("ok", "Lesson turned off");
      q.reload();
    });
  return (
    <Card title="What the alerts learned">
      <ErrorText error={q.error} />
      <div className="idea-filter-wide" data-testid="alert-learning">
        {b && <p>{headline(b)}</p>}
        {b && b.kinds.length > 0 && (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Alert</th>
                  <th>Right</th>
                  <th>Failed</th>
                  <th title="It said WAIT, and the idea won">Missed</th>
                  <th title="It said WAIT, and the idea lost">Loss avoided</th>
                  <th title="After fees, following every BUY and SELL, one trade at a time">
                    Per trade
                  </th>
                  <th>Now</th>
                </tr>
              </thead>
              <tbody>
                {b.kinds.map((g) => {
                  const [kind, label] = state(g);
                  return (
                    <tr key={`${g.kind}-${g.symbol}`}>
                      <td>
                        <b>{kindName(g.kind)}</b> <span className="muted">{g.symbol}</span>
                      </td>
                      <td>{g.right}</td>
                      <td>{g.failed}</td>
                      <td>{g.missed}</td>
                      <td>{g.saved}</td>
                      <td className={g.avg_r === null ? "" : g.avg_r >= 0 ? "pos" : "neg"}>
                        {g.avg_r === null ? "—" : rText(g.avg_r)}
                      </td>
                      <td title={g.doubted ?? `${g.trades} trades counted`}>
                        <Badge kind={kind}>{label}</Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {shown.length > 0 && (
          <>
            <p>
              <b>Lessons from Claude&apos;s nightly research</b>
            </p>
            <ul className="small">
              {shown.map((x) => (
                <li key={x.id}>
                  <Badge kind={x.status === "on" ? "ok" : "info"}>
                    {x.status === "on" ? "in use" : "being tested"}
                  </Badge>{" "}
                  {x.title} <span className="muted">({x.note || "waiting for new alerts"})</span>{" "}
                  <button
                    type="button"
                    disabled={a.busy}
                    aria-label={`Turn off: ${x.title}`}
                    onClick={() => void off(x.id)}
                  >
                    Turn off
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        <p className="muted small">
          Checked every night{b?.last ? ` (last: ${time(b.last.ts)}, ${b.last.note})` : ""}. A kind
          that loses after {b?.min_trades ?? 20} trades says WAIT by itself; bringing it back is a
          card for you. Learning only holds alerts back: it never places an order.
        </p>
      </div>
    </Card>
  );
}
