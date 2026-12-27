import { useState } from "react";
import { del, post, put, type Dec } from "../api";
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
  usd_at_sl?: Dec;
  usd_at_tp?: Dec;
  default_order_size?: number;
}
export interface Instrument {
  symbol: string;
  contract_value: Dec;
  unit: string;
  inverse: boolean;
  usd_per_point_per_lot: Dec;
  lots_for_usd_per_point: Dec;
  lots_for_usd_per_tick: Dec;
  tick_size: Dec;
  max_lots: number | null;
  /** Delta's profit on the open position gives the same figure; null: no position to check on */
  checked: boolean | null;
  default_order_size: number;
  usd_per_point_at_default: Dec;
  maker: Dec;
  taker: Dec;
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
  instruments?: Instrument[];
}

/** USD for `points` at `lots` (linear contracts: lots x contract value x points). */
export function usdFor(points: number, lots: number, perPointPerLot: number): number {
  return points * lots * perPointPerLot;
}

/** The fewest whole lots that make `usd` when the price moves `move`; null until both are set. */
export function lotsFor(usd: number, move: number, perPointPerLot: number): number | null {
  if (!(usd > 0 && move > 0 && perPointPerLot > 0)) return null;
  return Math.ceil(Number((usd / (move * perPointPerLot)).toPrecision(12)));
}

/** The first limit an order breaks, in plain words, and how many more. */
export function refusal(reason: string | null): string {
  const all = (reason ?? "").split("; ").filter(Boolean);
  const more = all.length - 1;
  return `${(all[0] ?? "see the limits above").replaceAll("_", " ")}${more > 0 ? ` (and ${more} more)` : ""}.`;
}

interface DryRun {
  price: Dec;
  notional: Dec;
  leverage: Dec;
  margin: Dec;
  fee: Dec;
  risk: { approved: boolean; reason: string | null };
}

/** "How many lots to make $X when the price moves Y", checked with a dry-run order: the server
 * prices it like a real one (POST /orders/preview) and sends nothing to Delta. */
function LotsCalculator({ list }: { list: Instrument[] }) {
  const usable = list.filter((i) => !i.inverse);
  const [sym, setSym] = useState(usable[0]?.symbol ?? "");
  const [usd, setUsd] = useState("1");
  const [move, setMove] = useState("1");
  const [run, setRun] = useState<(DryRun & { key: string }) | null>(null);
  const a = useAction();
  const inst = usable.find((i) => i.symbol === sym);
  if (!inst) return null;
  const lots = lotsFor(Number(usd), Number(move), Number(inst.usd_per_point_per_lot));
  const over = lots !== null && inst.max_lots !== null && lots > inst.max_lots;
  const key = `${sym}:${lots}`;
  const check = () =>
    a.run(async () => {
      const r = await post<DryRun>("/orders/preview", { symbol: sym, side: "buy", kind: "market", size: lots });
      setRun({ ...r, key });
    });
  const r = run?.key === key ? run : null;
  return (
    <div data-testid="lots-calc">
      <h4>How many lots?</h4>
      <div className="lots-row">
        <label className="field">
          <span>Symbol</span>
          <select value={sym} onChange={(e) => setSym(e.target.value)}>
            {usable.map((i) => (
              <option key={i.symbol}>{i.symbol}</option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>I want to make $</span>
          <input inputMode="decimal" value={usd} onChange={(e) => setUsd(e.target.value)} />
        </label>
        <label className="field">
          <span>when the price moves $</span>
          <input inputMode="decimal" value={move} onChange={(e) => setMove(e.target.value)} />
        </label>
        <button type="button" onClick={() => void check()} disabled={a.busy || lots === null || over}>
          Test this size (no order is sent)
        </button>
      </div>
      <p data-testid="lots-answer">
        {lots === null ? (
          "Fill in both amounts."
        ) : (
          <>
            <b>{fmt(lots, 0)} lots</b> = {String(Number((lots * Number(inst.contract_value)).toFixed(6)))} {inst.unit}. You lose the same if the
            price moves against you.
            {over && <span className="neg"> More than Delta allows ({fmt(inst.max_lots, 0)} lots).</span>}
          </>
        )}
      </p>
      <ErrorText error={a.error} />
      {r && (
        <p data-testid="lots-dry-run">
          At {fmt(r.price)}: order value <b>${fmt(r.notional, 2)}</b>, margin <b>${fmt(r.margin, 2)}</b> at{" "}
          {fmt(r.leverage)}x, fee to open <b>${fmt(r.fee, 2)}</b> before tax.{" "}
          {r.risk.approved ? "Your risk rules allow it." : `Your risk rules would refuse it: ${refusal(r.risk.reason)}`}
        </p>
      )}
    </div>
  );
}

/** A commission rate (0.0005) as a percent ("0.05 %"). */
export function pct(v: Dec): string {
  if (v === null || v === "") return "—";
  return `${String(Number((Number(v) * 100).toFixed(4)))} %`;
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
              <th className="num">$ at SL / TP</th>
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
                <td className="num">
                  {p.usd_at_sl != null && p.default_order_size ? (
                    <>
                      <span className="neg">-${fmt(p.usd_at_sl, 2)}</span> / <span className="pos">+${fmt(p.usd_at_tp, 2)}</span>
                      <div className="muted small">at {p.default_order_size} lots</div>
                    </>
                  ) : (
                    <span className="muted small">set a default size</span>
                  )}
                </td>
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
      {q.data?.instruments?.length ? (
        <div data-testid="instruments">
          <h4>What a point is worth</h4>
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th className="num">1 lot</th>
                <th className="num">1 lot, per $1.00 move</th>
                <th className="num">Lots for $1, per $1.00 move</th>
                <th className="num">Lots for $1, smallest move</th>
                <th className="num">At your default size</th>
                <th className="num">Fees maker / taker</th>
              </tr>
            </thead>
            <tbody>
              {q.data.instruments.map((i) => (
                <tr key={i.symbol}>
                  <td>{i.symbol}</td>
                  <td className="num">
                    {Number(i.contract_value)} {i.unit}
                  </td>
                  <td className="num">{i.inverse ? "inverse" : `$${String(i.usd_per_point_per_lot)}`}</td>
                  <td className="num">{i.lots_for_usd_per_point ? fmt(i.lots_for_usd_per_point, 0) : "—"}</td>
                  <td className="num">
                    {i.lots_for_usd_per_tick ? (
                      <>
                        {fmt(i.lots_for_usd_per_tick, 0)}
                        <div className="muted small">
                          per ${String(Number(i.tick_size))}
                          {i.max_lots && Number(i.lots_for_usd_per_tick) > i.max_lots
                            ? `, over Delta's max ${fmt(i.max_lots, 0)}`
                            : ""}
                        </div>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="num">
                    {i.default_order_size ? `${i.default_order_size} lots = $${fmt(i.usd_per_point_at_default, 3)} / point` : "—"}
                  </td>
                  <td className="num small">
                    {pct(i.maker)} / {pct(i.taker)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            Lot sizes come from Delta. One point = the price moving $1.00.
            {q.data.instruments
              .filter((i) => i.checked)
              .map((i) => ` ${i.symbol}: Delta's profit on your open position agrees.`)}
          </p>
          {q.data.instruments
            .filter((i) => i.checked === false)
            .map((i) => (
              <p key={i.symbol} className="neg">
                {i.symbol}: Delta's profit on your open position does not match this. Don't size from it.
              </p>
            ))}
          <LotsCalculator list={q.data.instruments} />
        </div>
      ) : null}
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
