import { put, type Strategy } from "../api";
import { Badge, Card, Empty, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";

export const STATES = ["research", "backtested", "paper", "live_small", "live"] as const;

export function Strategies() {
  const q = useQuery<Strategy[]>("/strategies");
  const a = useAction();
  const change = (s: Strategy, body: { state?: string; paused?: boolean }) =>
    a.run(async () => {
      await put(`/strategies/${encodeURIComponent(s.name)}/state`, body);
      toast("ok", `${s.name} updated`);
      q.reload();
    });
  return (
    <>
      <Card title="Strategies">
        <p className="muted">
          Strategies, the backtest runner and per-strategy PnL arrive in Phase 6. The lifecycle board below already works
          for strategies registered in the database; every change asks you to confirm it's you.
        </p>
        <ErrorText error={q.error ?? a.error} />
        {q.data?.length ? (
          <div className="board">
            {STATES.map((st) => (
              <div key={st} className="column">
                <h4>{st.replace("_", " ")}</h4>
                {q.data
                  ?.filter((s) => s.state === st)
                  .map((s) => (
                    <div key={s.name} className="card mini">
                      <b>{s.name}</b> {s.paused ? <Badge kind="info">paused</Badge> : <Badge kind="ok">running</Badge>}
                      <div className="muted small">
                        {time(s.updated_at)} {s.updated_by ?? ""}
                      </div>
                      <div className="row">
                        <select
                          aria-label={`State of ${s.name}`}
                          value={s.state}
                          onChange={(e) => void change(s, { state: e.target.value })}
                          disabled={a.busy}
                        >
                          {STATES.map((x) => (
                            <option key={x}>{x}</option>
                          ))}
                        </select>
                        <button className="small" disabled={a.busy} onClick={() => void change(s, { paused: !s.paused })}>
                          {s.paused ? "Start" : "Pause"}
                        </button>
                      </div>
                    </div>
                  ))}
              </div>
            ))}
          </div>
        ) : (
          <Empty>No strategies yet (Phase 6).</Empty>
        )}
      </Card>
      <Card title="Backtests">
        <Empty>The backtest runner and reports (equity curve, drawdown, trades, metrics) arrive in Phase 6.</Empty>
      </Card>
    </>
  );
}
