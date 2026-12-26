import { useMemo, useState } from "react";
import { type OlderCheck, put, type Strategy } from "../api";
import { IndicatorPanel } from "../components/IndicatorPanel";
import { BacktestPanel } from "../components/BacktestPanel";
import { changedKeys, StrategyForm, type StrategySchema } from "../components/StrategyForm";
import {
  cleanSettings,
  STRATEGY_NAME as INDICATOR,
  type BayesSettings,
} from "../indicator/bayes";
import { Badge, Card, Empty, ErrorText, Tabs, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useFirst, useQuery } from "../hooks";
import { BASE, navigate } from "../router";
import { STOPPED } from "../strategyNames";

export const STATES = [
  "research",
  "backtested",
  "paper",
  "live_small",
  "live",
] as const;
const TRADING = ["paper", "live_small", "live"];

/** What the strategy runner is doing for a strategy right now. */
function RunLine({ run }: { run: Record<string, unknown> | null | undefined }) {
  if (!run || run.phase === "flat" || !run.phase)
    return <div className="small muted">flat (no position)</div>;
  const side = run.side === 1 ? "long" : "short";
  const text =
    run.phase === "entry"
      ? `entry order: ${side} ${String(run.size)} ${String(run.symbol)} @ ${String(run.entry_price)}`
      : run.phase === "closing"
        ? `closing ${side} ${String(run.symbol)}`
        : `${side} ${String(run.size)} ${String(run.symbol)} · stop ${Number(run.stop).toFixed(2)}`;
  return (
    <div className="small" data-testid="run-line">
      <Badge kind={run.phase === "open" ? "ok" : "info"}>
        {String(run.phase)}
      </Badge>{" "}
      {text}
    </div>
  );
}

const OLDER_KIND = { held: "ok", lost: "critical", fading: "warning", few: "info", unknown: "info" } as const;
const perTrade = (v: number | null) => `${(v ?? 0) > 0 ? "+" : ""}${(v ?? 0).toFixed(2)}R a trade`;

/** Whether the live settings also made money on prices older than the months they were tuned on. */
export function OlderLine({ c }: { c: OlderCheck }) {
  return (
    <div className="small" data-testid="older-check">
      <Badge kind={OLDER_KIND[c.verdict]}>{c.words}</Badge>
      {c.verdict !== "unknown" && (
        <span className="muted">
          {" "}
          {perTrade(c.older.avg_r)} before ({c.older.trades} trades), {perTrade(c.recent.avg_r)} in the last{" "}
          {c.recent.days} days ({c.recent.trades}).
          {c.stale && " The live settings changed since this test."}
        </span>
      )}
      {c.verdict === "lost" && c.real_money && (
        <p className="error">Trades real money, but its settings only worked lately. Pause it if you don't trust it.</p>
      )}
    </div>
  );
}

interface StrategyEvent {
  ts: string;
  kind: string;
  detail: Record<string, unknown>;
}

/** The runner's log for one strategy: signals, entries, fills, stops, exits, skips. */
function Activity({ name }: { name: string }) {
  const q = useQuery<StrategyEvent[]>(
    `/strategies/${encodeURIComponent(name)}/events?limit=50`,
    {
      topics: ["orders", "positions"],
      pollMs: 30_000,
    },
  );
  if (!q.data?.length)
    return <Empty>No activity yet. Start the strategy to let it trade.</Empty>;
  return (
    <div className="scroll">
      <table data-testid={`activity-${name}`}>
        <thead>
          <tr>
            <th>Time</th>
            <th>What</th>
            <th>Details</th>
          </tr>
        </thead>
        <tbody>
          {q.data.map((e, i) => (
            <tr key={i}>
              <td className="small">{time(e.ts)}</td>
              <td>
                <Badge
                  kind={
                    e.kind === "error"
                      ? "critical"
                      : e.kind === "skip"
                        ? "info"
                        : "ok"
                  }
                >
                  {e.kind}
                </Badge>
              </td>
              <td className="small">
                {Object.entries(e.detail)
                  .map(
                    ([k, v]) =>
                      `${k}: ${typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}`,
                  )
                  .join(" · ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Strategies({ name }: { name?: string } = {}) {
  const q = useQuery<Strategy[]>("/strategies");
  const a = useAction();
  // /strategies/<name> opens that strategy's settings (e.g. from the Bot page)
  const [open, setOpen] = useState<string | null>(name ?? null);
  const selected = q.data?.find((s) => s.name === open);
  const [showAll, setShowAll] = useState(false);
  const first = useFirst(q.data);
  const folded = (s: Strategy) =>
    STOPPED.includes(s.name) && !!s.paused && s.name !== name && !!first?.find((x) => x.name === s.name)?.paused;
  const stopped = q.data?.filter(folded).length ?? 0;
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
          <b>Start</b> lets the strategy runner trade it (state paper, on
          testnet) with its saved settings: entries, an exchange-side stop,
          trailing and exits all go through Risk → Execution. Starting and
          changing a trading strategy ask you to confirm it's you; <b>Pause</b>{" "}
          never does (a held position keeps its stop and is still managed). One
          strategy per symbol; don't let TradingView alerts trade the same
          symbol.
        </p>
        <ErrorText error={q.error ?? a.error} />
        {q.data?.length ? (
          <div className="board">
            {STATES.map((st) => (
              <div key={st} className="column">
                <h4>{st.replace("_", " ")}</h4>
                {q.data
                  ?.filter((s) => s.state === st && (showAll || !folded(s)))
                  .map((s) => (
                    <div
                      key={s.name}
                      className="card mini"
                      data-testid={`strategy-${s.name}`}
                    >
                      <b>{s.name}</b>{" "}
                      {!s.has_runner ? (
                        <Badge kind="info">chart only</Badge>
                      ) : s.paused || !TRADING.includes(s.state) ? (
                        <Badge kind="info">stopped</Badge>
                      ) : (
                        <Badge kind="ok">trading</Badge>
                      )}
                      {s.has_runner && (
                        <RunLine
                          run={
                            s.run as Record<string, unknown> | null | undefined
                          }
                        />
                      )}
                      {s.older && <OlderLine c={s.older} />}
                      {s.description && (
                        <p className="small strategy-desc">{s.description}</p>
                      )}
                      {s.name === "vj_bayes_ob" && (
                        <p className="small">
                          <a
                            href={`${BASE}/trade`}
                            onClick={(e) => (
                              e.preventDefault(),
                              navigate("/trade")
                            )}
                          >
                            Open on the chart →
                          </a>
                        </p>
                      )}
                      <div className="muted small">
                        {time(s.updated_at)} {s.updated_by ?? ""}
                      </div>
                      <div className="row">
                        <select
                          className="small"
                          aria-label={`State of ${s.name}`}
                          value={s.state}
                          onChange={(e) =>
                            void change(s, { state: e.target.value })
                          }
                          disabled={a.busy}
                        >
                          {STATES.map((x) => (
                            <option key={x}>{x}</option>
                          ))}
                        </select>
                        <button
                          className="small"
                          aria-expanded={open === s.name}
                          onClick={() =>
                            setOpen(open === s.name ? null : s.name)
                          }
                        >
                          {open === s.name ? "Hide settings" : "Settings"}
                        </button>
                        {s.has_runner &&
                          (s.paused || !TRADING.includes(s.state) ? (
                            <button
                              className="small primary"
                              disabled={a.busy}
                              onClick={() =>
                                void change(
                                  s,
                                  TRADING.includes(s.state)
                                    ? { paused: false }
                                    : { state: "paper", paused: false },
                                )
                              }
                            >
                              Start
                            </button>
                          ) : (
                            <button
                              className="small danger"
                              disabled={a.busy}
                              onClick={() => void change(s, { paused: true })}
                            >
                              Pause
                            </button>
                          ))}
                      </div>
                    </div>
                  ))}
              </div>
            ))}
          </div>
        ) : (
          <Empty>No strategies registered.</Empty>
        )}
        {stopped > 0 && (
          <button className="small" onClick={() => setShowAll((v) => !v)}>
            {showAll ? "Hide" : "Show"} {stopped} stopped bots
          </button>
        )}
      </Card>
      {selected && (
        <div
          ref={(el) => {
            if (el && name === selected.name)
              el.scrollIntoView({ block: "start" });
          }}
        >
          <Card title={`Settings · ${selected.name}`}>
            {selected.name === INDICATOR ? (
              <IndicatorSettings
                params={selected.params as Record<string, unknown>}
                onSaved={() => q.reload()}
              />
            ) : selected.schema ? (
              <TwoSettings
                key={selected.name}
                s={selected}
                onSaved={() => q.reload()}
              />
            ) : (
              <p className="muted">This strategy has no settings form.</p>
            )}
            {selected.has_runner && (
              <>
                <h4>Activity</h4>
                <Activity name={selected.name} />
              </>
            )}
          </Card>
        </div>
      )}
      <Card title="Backtests">
        {q.data && <BacktestPanel strategies={q.data} />}
      </Card>
    </>
  );
}

/** Settings where paper and live differ, in words: "Trailing stop: paper 8, live 10". */
export function paperVsLive(
  schema: StrategySchema,
  live: Record<string, unknown>,
  paper: Record<string, unknown>,
): string[] {
  const a = { ...schema.defaults, ...live };
  const b = { ...schema.defaults, ...paper };
  const say = (f: StrategySchema["fields"][number], v: unknown) =>
    typeof v === "boolean"
      ? v
        ? "on"
        : "off"
      : (Array.isArray(v) ? v : [v])
          .map((x) => f.labels?.[String(x)] ?? String(x))
          .join(" + ");
  return changedKeys(schema.fields, a, b).map((k) => {
    const f = schema.fields.find((x) => x.key === k)!;
    return `${f.label}: paper ${say(f, b[k])}, live ${say(f, a[k])}`;
  });
}

/** A strategy's paper and live settings, one form at a time; opens on the set it trades with. */
export function TwoSettings({
  s,
  onSaved,
}: {
  s: Strategy;
  onSaved: () => void;
}) {
  const [paper, setPaper] = useState(s.state === "paper");
  const schema = s.schema as unknown as StrategySchema;
  const live = (s.params ?? {}) as Record<string, unknown>;
  const papers = (s.paper_params ?? live) as Record<string, unknown>;
  const diff = paperVsLive(schema, live, papers);
  const inUse =
    s.state === "paper"
      ? "Now trading on the paper settings."
      : ["live", "live_small"].includes(s.state)
        ? "Now trading on the live settings."
        : "Not trading now. Paper uses the paper settings, live the live ones.";
  return (
    <>
      <Tabs
        tabs={[
          ["paper", "Paper settings"],
          ["live", "Live settings"],
        ]}
        value={paper ? "paper" : "live"}
        onChange={(v) => setPaper(v === "paper")}
      />
      <p className="small muted">{inUse}</p>
      <div className="small" data-testid="paper-vs-live">
        {diff.length === 0 ? (
          <p className="muted">Paper and live are the same.</p>
        ) : (
          <ul>
            {diff.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        )}
      </div>
      <StrategyForm
        key={paper ? "paper" : "live"}
        name={s.name}
        schema={schema}
        params={paper ? papers : live}
        paper={paper}
        trading={TRADING.includes(s.state)}
        onSaved={onSaved}
      />
    </>
  );
}

/** The chart indicator's settings (same panel as on the Charts page). */
function IndicatorSettings({
  params,
  onSaved,
}: {
  params: Record<string, unknown>;
  onSaved: () => void;
}) {
  const saved = useMemo(() => cleanSettings(params), [params]);
  const [edit, setEdit] = useState<{
    base: BayesSettings;
    value: BayesSettings;
  } | null>(null);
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
