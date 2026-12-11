import { useMemo, useState } from "react";
import { put, type Strategy } from "../api";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { StrategyForm, type StrategySchema } from "../components/StrategyForm";
import { cleanSettings, STRATEGY_NAME as INDICATOR, type BayesSettings } from "../indicator/bayes";
import { Badge, Card, Empty, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";
import { BASE, navigate } from "../router";

export const STATES = ["research", "backtested", "paper", "live_small", "live"] as const;

export function Strategies() {
  const q = useQuery<Strategy[]>("/strategies");
  const a = useAction();
  const [open, setOpen] = useState<string | null>(null);
  const selected = q.data?.find((s) => s.name === open);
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
          Each strategy moves through research → backtested → paper → live small → live. Changing its state asks you to
          confirm it's you. Only strategies with a running agent can be started; the strategy runner (orders from the app)
          comes next, until then orders come from TradingView alerts and the trade ticket.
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
                    <div key={s.name} className="card mini" data-testid={`strategy-${s.name}`}>
                      <b>{s.name}</b>{" "}
                      {!s.has_runner ? (
                        <Badge kind="info">no runner yet</Badge>
                      ) : s.paused ? (
                        <Badge kind="info">paused</Badge>
                      ) : (
                        <Badge kind="ok">running</Badge>
                      )}
                      {s.description && <p className="small strategy-desc">{s.description}</p>}
                      {s.name === "vj_bayes_ob" && (
                        <p className="small">
                          <a href={`${BASE}/charts`} onClick={(e) => (e.preventDefault(), navigate("/charts"))}>
                            Open on the chart →
                          </a>
                        </p>
                      )}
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
                        <button
                          className="small"
                          aria-expanded={open === s.name}
                          onClick={() => setOpen(open === s.name ? null : s.name)}
                        >
                          {open === s.name ? "Hide settings" : "Settings"}
                        </button>
                        {s.has_runner && (
                          <button className="small" disabled={a.busy} onClick={() => void change(s, { paused: !s.paused })}>
                            {s.paused ? "Start" : "Pause"}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
              </div>
            ))}
          </div>
        ) : (
          <Empty>No strategies registered.</Empty>
        )}
      </Card>
      {selected && (
        <Card title={`Settings · ${selected.name}`}>
          {selected.name === INDICATOR ? (
            <IndicatorSettings params={selected.params as Record<string, unknown>} onSaved={() => q.reload()} />
          ) : selected.schema ? (
            <StrategyForm
              name={selected.name}
              schema={selected.schema as unknown as StrategySchema}
              params={(selected.params ?? {}) as Record<string, unknown>}
              trading={["paper", "live_small", "live"].includes(selected.state)}
              onSaved={() => q.reload()}
            />
          ) : (
            <p className="muted">This strategy has no settings form.</p>
          )}
        </Card>
      )}
      <Card title="Backtests">
        <p className="muted">
          Backtests run from the server shell for now (<code>python -m engine.scripts.backtest_mtf</code>); results for
          mtf_trend are in its card above and in docs/strategies/mtf_trend.md. Running them from here, with equity curve
          and trade list, comes with the strategy runner.
        </p>
      </Card>
    </>
  );
}

/** The chart indicator's settings (same panel as on the Charts page). */
function IndicatorSettings({ params, onSaved }: { params: Record<string, unknown>; onSaved: () => void }) {
  const saved = useMemo(() => cleanSettings(params), [params]);
  const [edit, setEdit] = useState<{ base: BayesSettings; value: BayesSettings } | null>(null);
  const value = edit && edit.base === saved ? edit.value : saved;
  return (
    <IndicatorPanel
      value={value}
      saved={saved}
      onChange={(v) => setEdit({ base: saved, value: v })}
      onSaved={onSaved}
      alwaysOpen
    />
  );
}
