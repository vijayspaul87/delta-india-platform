import { useState } from "react";
import { del, put, type Dec } from "../api";
import { fmt, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Card, Empty, ErrorText, toast } from "./ui";

export interface Preset {
  symbol: string;
  stop_points: Dec;
  target_points: Dec;
  reward_risk: Dec;
  updated_by: string;
  updated_at: string;
}
export interface PresetSuggestion {
  symbol: string;
  price: Dec;
  atr_15m: Dec;
  stop_points: Dec;
  target_points: Dec;
  stop_pct: Dec;
  reward_risk: Dec;
  basis: string;
}
interface PresetsResp {
  presets: Preset[];
  suggestions: PresetSuggestion[];
}

/** "1 : 3" from stop / target points, or "" when either is missing. */
export function ratioText(stop: string, target: string): string {
  const s = Number(stop);
  const t = Number(target);
  return s > 0 && t > 0 ? `1 : ${(t / s).toFixed(2).replace(/\.?0+$/, "")}` : "";
}

/** Risk page: SL / TP in price points per symbol, overriding the stop % and R:R. */
export function BracketPresets() {
  const q = useQuery<PresetsResp>("/bracket-presets");
  const [form, setForm] = useState({ symbol: "", stop: "", target: "" });
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put(`/bracket-presets/${encodeURIComponent(form.symbol)}`, {
        stop_points: form.stop,
        target_points: form.target,
      });
      toast("ok", `${form.symbol}: SL ${form.stop} / TP ${form.target} points saved`);
      setForm({ symbol: "", stop: "", target: "" });
      q.reload();
    });
  const remove = (symbol: string) =>
    a.run(async () => {
      await del(`/bracket-presets/${encodeURIComponent(symbol)}`);
      toast("ok", `${symbol}: preset removed (the stop % and R:R apply again)`);
      q.reload();
    });
  const use = (s: PresetSuggestion) =>
    setForm({ symbol: s.symbol, stop: String(s.stop_points), target: String(s.target_points) });
  const valid = form.symbol && Number(form.stop) > 0 && Number(form.target) > 0;
  return (
    <Card title="Stop-loss / take-profit in points, per symbol">
      <p className="muted small">
        A row replaces the stop % and R:R for that symbol in the order ticket, Mattermost setups and TradingView entries.
        Delete it to go back to the %. Changes ask you to confirm it's you.
      </p>
      <ErrorText error={q.error ?? a.error} />
      {q.data?.presets.length ? (
        <table data-testid="presets">
          <thead>
            <tr>
              <th>Symbol</th>
              <th className="num">SL points</th>
              <th className="num">TP points</th>
              <th className="num">R:R</th>
              <th>Changed</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {q.data.presets.map((p) => (
              <tr key={p.symbol}>
                <td>{p.symbol}</td>
                <td className="num">{fmt(p.stop_points)}</td>
                <td className="num">{fmt(p.target_points)}</td>
                <td className="num">1 : {fmt(p.reward_risk)}</td>
                <td className="small">{time(p.updated_at)}</td>
                <td>
                  <button
                    className="small"
                    onClick={() => setForm({ symbol: p.symbol, stop: String(p.stop_points), target: String(p.target_points) })}
                  >
                    Edit
                  </button>{" "}
                  <button className="small danger" onClick={() => void remove(p.symbol)} disabled={a.busy}>
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Empty>No presets: every symbol uses the stop % and R:R above.</Empty>
      )}
      {q.data?.suggestions.length ? (
        <div data-testid="suggestions">
          <h4>From the data (auto-fill)</h4>
          <ul className="list small">
            {q.data.suggestions.map((s) => (
              <li key={s.symbol}>
                <b>{s.symbol}</b> at {fmt(s.price)}: typical 15m move (ATR) {fmt(s.atr_15m)} points → SL{" "}
                <b>{fmt(s.stop_points)}</b> ({fmt(s.stop_pct)} %), TP <b>{fmt(s.target_points)}</b> (1 : {fmt(s.reward_risk)}){" "}
                <button className="small" onClick={() => use(s)}>
                  Use
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="row">
        <input
          aria-label="Preset symbol"
          placeholder="Symbol (BTCUSD)"
          value={form.symbol}
          onChange={(e) => setForm({ ...form, symbol: e.target.value.toUpperCase().trim() })}
        />
        <input
          aria-label="SL points"
          placeholder="SL points"
          inputMode="decimal"
          value={form.stop}
          onChange={(e) => setForm({ ...form, stop: e.target.value })}
        />
        <input
          aria-label="TP points"
          placeholder="TP points"
          inputMode="decimal"
          value={form.target}
          onChange={(e) => setForm({ ...form, target: e.target.value })}
        />
        <span className="muted">{ratioText(form.stop, form.target)}</span>
        <button className="primary" disabled={!valid || a.busy} onClick={() => void save()}>
          {q.data?.presets.some((p) => p.symbol === form.symbol) ? "Save" : "Add"}
        </button>
      </div>
    </Card>
  );
}
