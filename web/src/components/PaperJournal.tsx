// The journal's Paper tab: every simulated trade of the bot and the strategies, judged like a
// pro would (win rate, profit factor, expectancy, R, drawdown, streaks), with an equity curve,
// a per-strategy and long / short split, and notes on each trade.
import { useMemo, useState } from "react";
import { put } from "../api";
import { duration, fmt, pnlClass, price, signed, time, signedUsd } from "../format";
import { useAction, useQuery } from "../hooks";
import { PAPER_SIZE } from "./BotLeaderboard";
import { groupStats, noTarget, paperStats, pfText, type PaperStats, type PaperTrade } from "../paperStats";
import { Link } from "../router";
import { TradeAnalysis } from "./TradeAnalysis";
import { Card, Empty, ErrorText, toast } from "./ui";

const RESULT: Record<string, [string, string]> = {
  tp: ["TP", "pos"],
  sl: ["SL", "neg"],
  trail: ["Trail", ""],
  closed: ["Closed", ""],
};

const r2 = (v: number | null) => (v === null ? "—" : `${v >= 0 ? "+" : ""}${fmt(v, 2)}R`);
const usd = signedUsd;

export function PaperJournal({ symbols }: { symbols: string[] }) {
  const [strategy, setStrategy] = useState("");
  const [symbol, setSymbol] = useState("");
  const [days, setDays] = useState("30");
  const [shown, setShown] = useState(50);
  const q = useQuery<{ trades: PaperTrade[]; strategies: string[] }>(
    `/journal/paper?days=${days}${strategy ? `&strategy=${encodeURIComponent(strategy)}` : ""}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`,
    { pollMs: 60_000 },
  );
  const trades = useMemo(() => q.data?.trades ?? [], [q.data]);
  const s = useMemo(() => paperStats(trades), [trades]);
  const byStrategy = useMemo(() => groupStats(trades, (t) => t.strategy), [trades]);
  const bySide = useMemo(
    () => groupStats(trades, (t) => (t.side === "long" ? "Long" : "Short")),
    [trades],
  );
  return (
    <div className="paper-journal" data-testid="paper-journal">
      <Card
        title="Paper trading"
        actions={
          <div className="row">
            <select aria-label="Strategy filter" value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="">all strategies</option>
              {(q.data?.strategies ?? []).map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
            <select aria-label="Symbol filter" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              <option value="">all symbols</option>
              {symbols.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
            <select aria-label="Period" value={days} onChange={(e) => setDays(e.target.value)}>
              <option value="1">today and yesterday</option>
              <option value="7">7 days</option>
              <option value="30">30 days</option>
              <option value="90">90 days</option>
              <option value="0">all time</option>
            </select>
          </div>
        }
      >
        <p className="muted small">{PAPER_SIZE}</p>
        <div className="pj-grid">
          <div className="journal-stats pj-stats" data-testid="paper-stats">
            <Big label="Net" value={usd(s.closed ? s.net : null)} cls={pnlClass(s.net)} />
            <Big
              label="Win rate"
              value={s.winRate === null ? "—" : `${fmt(s.winRate, 0)}%`}
              sub={`${s.wins} won · ${s.losses} lost${s.open ? ` · ${s.open} open` : ""}`}
            />
            <Big label="Profit factor" value={pfText(s.profitFactor)} sub="gross win ÷ gross loss" />
            <Big label="Expectancy" value={usd(s.expectancy)} sub="per trade" />
            <Big label="Average R" value={r2(s.avgR)} />
            <Big
              label="Avg win / loss"
              value={`${usd(s.avgWin)} / ${usd(s.avgLoss)}`}
            />
            <Big label="Max drawdown" value={s.maxDrawdown ? `−$${fmt(s.maxDrawdown)}` : "$0.00"} cls={s.maxDrawdown ? "neg" : ""} />
            <Big label="Streaks" value={`${s.bestStreak}W / ${s.worstStreak}L`} sub="longest" />
          </div>
          <Equity s={s} />
        </div>
        <p className="muted small">
          Simulated on live prices, no orders. A trade counts once it fills (refused ideas and
          expired limit entries are left out). R = PnL ÷ the risk it was sized for. Judge a
          strategy after 20+ closed trades.
        </p>
        <ErrorText error={q.error} />
      </Card>

      {s.closed > 0 && (
        <div className="pj-splits">
          <Card title="By strategy">
            <SplitTable rows={byStrategy} onPick={(name) => setStrategy(strategy === name ? "" : name)} picked={strategy} />
          </Card>
          <Card title="Long vs short">
            <SplitTable rows={bySide} />
          </Card>
        </div>
      )}

      <Card title={`Trades (${trades.length})`}>
        {q.data && !trades.length ? (
          <Empty>No paper trades in this period. Paper strategies and the bot trade here.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="pj-table" data-testid="paper-trades">
              <thead>
                <tr>
                  <th>Opened</th>
                  <th>Strategy</th>
                  <th>Side</th>
                  <th>Entry → exit</th>
                  <th>Result</th>
                  <th className="num">R</th>
                  <th className="num">PnL</th>
                  <th>Held</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {trades.slice(0, shown).map((t) => (
                  <Row key={t.key} t={t} onSaved={q.reload} />
                ))}
              </tbody>
            </table>
            {trades.length > shown && (
              <button type="button" className="small-btn" onClick={() => setShown(shown + 100)}>
                Show more ({trades.length - shown})
              </button>
            )}
          </div>
        )}
      </Card>
    </div>
  );
}

function Big({ label, value, sub, cls = "" }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="jstat">
      <span className="muted small">{label}</span>
      <b className={cls}>{value}</b>
      {sub && <span className="muted small">{sub}</span>}
    </div>
  );
}

/** The running total of closed trades as a line, zero dashed, green above / red below. */
function Equity({ s }: { s: PaperStats }) {
  const W = 360;
  const H = 120;
  const pts = s.equity;
  if (pts.length < 2)
    return <div className="pj-equity muted small">The equity curve shows after 2 closed trades.</div>;
  const vals = [0, ...pts.map((p) => p.v)];
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = hi - lo || 1;
  const x = (i: number) => (i / pts.length) * W;
  const y = (v: number) => H - 6 - ((v - lo) / span) * (H - 12);
  const d = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1]!.v;
  return (
    <figure className="pj-equity" aria-label="Equity curve">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Running total ${usd(last)}`}>
        <line x1={0} x2={W} y1={y(0)} y2={y(0)} className="pj-zero" />
        <path d={`${d} L${W},${y(0)} L0,${y(0)} Z`} className={last >= 0 ? "pj-fill pos" : "pj-fill neg"} />
        <path d={d} className={last >= 0 ? "pj-line pos" : "pj-line neg"} />
      </svg>
      <figcaption className="small muted">
        Running total over {pts.length} closed trades: <b className={pnlClass(last)}>{usd(last)}</b>
      </figcaption>
    </figure>
  );
}

function SplitTable({
  rows,
  onPick,
  picked,
}: {
  rows: { name: string; s: PaperStats }[];
  onPick?: (name: string) => void;
  picked?: string;
}) {
  return (
    <table className="pj-split">
      <thead>
        <tr>
          <th />
          <th className="num">Trades</th>
          <th className="num">Win</th>
          <th className="num">PF</th>
          <th className="num">Avg R</th>
          <th className="num">Net</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ name, s }) => (
          <tr key={name} className={picked === name ? "on" : ""}>
            <td>
              {onPick ? (
                <button type="button" className="link" onClick={() => onPick(name)} title="Show only this strategy">
                  {name}
                </button>
              ) : (
                name
              )}
              {s.closed < 20 && <span className="muted small" title="Under 20 closed trades: too early to judge"> ·</span>}
            </td>
            <td className="num">{s.closed}</td>
            <td className="num">{s.winRate === null ? "—" : `${fmt(s.winRate, 0)}%`}</td>
            <td className="num">{pfText(s.profitFactor)}</td>
            <td className="num">{r2(s.avgR)}</td>
            <td className={`num ${pnlClass(s.net)}`}>{usd(s.net)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Row({ t, onSaved }: { t: PaperTrade; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const r = t.r_multiple === null ? null : Number(t.r_multiple);
  const pnl = t.pnl_usd === null ? null : Number(t.pnl_usd);
  const [label, cls] = t.status === "open" ? ["open", "info"] : (RESULT[t.result ?? ""] ?? [t.result ?? "—", ""]);
  return (
    <>
      <tr className={`pj-row ${open ? "open" : ""}`} onClick={() => setOpen(!open)}>
        <td className="small">{time(t.opened_at)}</td>
        <td>
          {t.strategy}
          {t.note && <span title="Has a note"> ✎</span>}
        </td>
        <td>
          <span className={`side-pill ${t.side}`}>{t.side === "long" ? "L" : "S"}</span> {t.symbol}
        </td>
        <td className="small">
          {price(t.entry)} → {t.exit_price ? price(t.exit_price) : "…"}
        </td>
        <td>
          <span className={`pj-res ${cls}`}>{label}</span>
        </td>
        <td className={`num ${r === null ? "" : r >= 0 ? "pos" : "neg"}`}>{r2(r)}</td>
        <td className={`num ${pnlClass(pnl)}`}>{pnl === null ? "—" : `${signed(pnl)}`}</td>
        <td className="small muted">{duration(t.duration_s)}</td>
        <td>
          <button type="button" className="link" aria-expanded={open} aria-label={`Details of ${t.key}`}>
            {open ? "▴" : "▾"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="pj-detail">
          <td colSpan={9}>
            <div className="pj-detail-grid">
              <dl className="calc">
                <dt>Size</dt>
                <dd>{fmt(t.size, 0)} lots ({t.entry_kind})</dd>
                <dt>Stop-loss / TP</dt>
                <dd>
                  {price(t.stop_loss)} /{" "}
                  {noTarget(t.entry, t.take_profit) ? "none" : price(t.take_profit)}
                </dd>
                <dt>Risk</dt>
                <dd>${fmt(t.risk_usd)}</dd>
                <dt>Setup</dt>
                <dd className="small">{t.setup_id}</dd>
                <dt>Closed</dt>
                <dd>{t.closed_at ? time(t.closed_at) : "still open"}</dd>
              </dl>
              <PaperNote t={t} onSaved={onSaved} />
            </div>
            <TradeAnalysis tradeKey={t.key} />
            <p className="small">
              <Link to={`/trade/${encodeURIComponent(t.symbol)}`}>Open {t.symbol} on the chart →</Link>
            </p>
          </td>
        </tr>
      )}
    </>
  );
}

const TAGS = ["clean setup", "against trend", "news", "chop", "late entry", "would take live"];

function PaperNote({ t, onSaved }: { t: PaperTrade; onSaved: () => void }) {
  const [note, setNote] = useState(t.note?.note ?? "");
  const [tags, setTags] = useState<string[]>(t.note?.tags ?? []);
  const [rating, setRating] = useState<number | null>(t.note?.rating ?? null);
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put(`/journal/${encodeURIComponent(t.key)}/note`, { note, tags, rating });
      toast("ok", "Note saved");
      onSaved();
    });
  return (
    <div className="note-editor">
      <textarea
        aria-label="Paper trade note"
        rows={2}
        placeholder="Would you take this one live? Why?"
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="tag-row">
        {[...new Set([...TAGS, ...tags])].map((x) => (
          <button
            type="button"
            key={x}
            className={`tag ${tags.includes(x) ? "on" : ""}`}
            aria-pressed={tags.includes(x)}
            onClick={() => setTags(tags.includes(x) ? tags.filter((y) => y !== x) : [...tags, x])}
          >
            {x}
          </button>
        ))}
      </div>
      <div className="row">
        <span className="stars" role="radiogroup" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((k) => (
            <button
              type="button"
              key={k}
              role="radio"
              aria-checked={rating === k}
              aria-label={`${k} star${k > 1 ? "s" : ""}`}
              className={rating !== null && k <= rating ? "on" : ""}
              onClick={() => setRating(rating === k ? null : k)}
            >
              ★
            </button>
          ))}
        </span>
        <span className="spacer" />
        <button type="button" className="primary small" disabled={a.busy} onClick={() => void save()}>
          Save note
        </button>
      </div>
      <ErrorText error={a.error} />
    </div>
  );
}
