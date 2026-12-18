// Trade journal: every trade from opening to flat, explained, with the owner's notes.
import { useMemo, useState } from "react";
import { put, type AppConfig, type Dec } from "../api";
import { Badge, Card, Empty, ErrorText, Tabs, toast } from "../components/ui";
import { PaperJournal } from "../components/PaperJournal";
import { AnalysisTab, TradeAnalysis } from "../components/TradeAnalysis";
import { MarketJournal } from "../components/MarketJournal";
import { duration, fmt, num, pnlClass, price, signed, time } from "../format";
import { useAction, useQuery } from "../hooks";
import { Link, navigate } from "../router";

export interface JournalTrade {
  key: string;
  symbol: string;
  side: "long" | "short";
  status: "open" | "closed";
  size: Dec;
  entry_price: Dec;
  exit_price: Dec;
  opened_at: string;
  closed_at: string | null;
  duration_s: number;
  leverage: Dec;
  margin: Dec;
  pnl: Dec;
  fees_est: Dec;
  net: Dec;
  roe_pct: Dec;
  r_multiple: Dec;
  stop_loss: Dec;
  take_profit: Dec;
  best_price: Dec;
  worst_price: Dec;
  entry_source: string;
  exit_source: string | null;
  story: string[];
  observations: string[];
  timeline: { ts: string; text: string }[];
  note: { note: string; tags: string[]; rating: number | null } | null;
}

export const SOURCE_LABEL: Record<string, string> = {
  manual: "You",
  tradingview: "TradingView",
  strategy: "Strategy",
  stop_loss: "Stop-loss",
  take_profit: "Take-profit",
  kill_switch: "Kill switch",
  liquidation: "Liquidation",
  adl: "Auto-deleverage",
  external: "Outside app",
};
const label = (s: string | null) => (s ? (SOURCE_LABEL[s] ?? s) : "still open");

/** Totals for the trades shown: closed count, win rate, net PnL, average R. */
export function summarize(trades: JournalTrade[]) {
  const closed = trades.filter(
    (t) => t.status === "closed" && num(t.net) !== null,
  );
  const wins = closed.filter((t) => (num(t.net) ?? 0) > 0).length;
  const net = closed.reduce((a, t) => a + (num(t.net) ?? 0), 0);
  const rs = closed
    .map((t) => num(t.r_multiple))
    .filter((r): r is number => r !== null);
  return {
    closed: closed.length,
    open: trades.length - closed.length,
    winRate: closed.length ? (wins / closed.length) * 100 : null,
    net,
    avgR: rs.length ? rs.reduce((a, b) => a + b, 0) / rs.length : null,
  };
}

const JOURNAL_TABS = [
  ["real", "Real trades"],
  ["paper", "Paper trades"],
  ["market", "Market"],
  ["analysis", "Analysis"],
] as const;

export function Journal({ cfg, tab }: { cfg: AppConfig; tab?: string }) {
  const current = tab === "paper" || tab === "analysis" || tab === "market" ? tab : "real";
  return (
    <>
      <Tabs
        tabs={JOURNAL_TABS}
        value={current}
        onChange={(t) => navigate(t === "real" ? "/journal" : `/journal/${t}`)}
      />
      {current === "paper" ? (
        <PaperJournal symbols={cfg.symbols} />
      ) : current === "analysis" ? (
        <AnalysisTab />
      ) : current === "market" ? (
        <MarketJournal />
      ) : (
        <RealJournal cfg={cfg} />
      )}
    </>
  );
}

function RealJournal({ cfg }: { cfg: AppConfig }) {
  const [symbol, setSymbol] = useState("");
  const [status, setStatus] = useState<"" | "open" | "closed">("");
  const q = useQuery<JournalTrade[]>(
    `/journal?limit=100${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`,
    {
      topics: ["fills"],
    },
  );
  const trades = useMemo(
    () => (q.data ?? []).filter((t) => !status || t.status === status),
    [q.data, status],
  );
  const s = summarize(trades);
  return (
    <div className="journal">
      <Card
        title="Trade journal"
        actions={
          <div className="row">
            <select
              aria-label="Symbol filter"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
            >
              <option value="">all symbols</option>
              {cfg.symbols.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
            <select
              aria-label="Status filter"
              value={status}
              onChange={(e) => setStatus(e.target.value as typeof status)}
            >
              <option value="">open and closed</option>
              <option value="closed">closed</option>
              <option value="open">open</option>
            </select>
          </div>
        }
      >
        <div className="journal-stats" data-testid="journal-stats">
          <Stat label="Closed trades" value={String(s.closed)} />
          <Stat label="Open" value={String(s.open)} />
          <Stat
            label="Win rate"
            value={s.winRate === null ? "—" : `${fmt(s.winRate, 0)}%`}
          />
          <Stat
            label="Net PnL (est.)"
            value={`${signed(s.net)} USD`}
            cls={pnlClass(s.net)}
          />
          <Stat
            label="Average R"
            value={
              s.avgR === null
                ? "—"
                : `${s.avgR >= 0 ? "+" : ""}${fmt(s.avgR, 2)}R`
            }
          />
        </div>
        <p className="muted small">
          Each trade runs from the first fill that opens a position to the fill
          that makes it flat. Fees are estimated from the product's rates;
          funding is not included.
        </p>
        <ErrorText error={q.error} />
      </Card>
      {q.data && !trades.length && (
        <Card>
          <Empty>
            No trades yet. Once an order fills, it shows up here with what
            happened.
          </Empty>
        </Card>
      )}
      {trades.map((t, i) => (
        <TradeCard key={t.key} t={t} startOpen={i === 0} onSaved={q.reload} />
      ))}
    </div>
  );
}

function Stat({
  label,
  value,
  cls = "",
}: {
  label: string;
  value: string;
  cls?: string;
}) {
  return (
    <div className="jstat">
      <span className="muted small">{label}</span>
      <b className={cls}>{value}</b>
    </div>
  );
}

function TradeCard({
  t,
  startOpen,
  onSaved,
}: {
  t: JournalTrade;
  startOpen: boolean;
  onSaved: () => void;
}) {
  const [open, setOpen] = useState(startOpen);
  const r = num(t.r_multiple);
  return (
    <section
      className={`card trade-card ${t.side}`}
      data-testid={`trade-${t.key}`}
    >
      <button
        type="button"
        className="trade-head"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={`side-pill ${t.side}`}>{t.side.toUpperCase()}</span>
        <span className="th-main">
          <b>
            {fmt(t.size, 0)} {t.symbol}
          </b>{" "}
          <span className="muted">
            {price(t.entry_price)} →{" "}
            {t.status === "closed" ? price(t.exit_price) : "open"}
          </span>
          <span className="th-flow small">
            {label(t.entry_source)} → {label(t.exit_source)} ·{" "}
            {duration(t.duration_s)} · {time(t.opened_at)}
          </span>
        </span>
        <span className="th-result">
          {t.status === "closed" ? (
            <>
              <b className={pnlClass(t.net)}>{signed(t.net)} USD</b>
              <span className="small muted">
                {num(t.roe_pct) !== null && `${signed(t.roe_pct, 1)}% ROE`}
                {r !== null && ` · ${r >= 0 ? "+" : ""}${fmt(r, 2)}R`}
              </span>
            </>
          ) : (
            <Badge kind="info">open</Badge>
          )}
        </span>
        <span className="chev" aria-hidden="true">
          {open ? "▴" : "▾"}
        </span>
      </button>
      {open && (
        <div className="trade-body">
          <div className="story" data-testid="trade-story">
            {t.story.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </div>
          {t.observations.length > 0 && (
            <div className="obs">
              <h4>Worth a look</h4>
              <ul>
                {t.observations.map((o) => (
                  <li key={o}>{o}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="trade-cols">
            <div>
              <h4>Timeline</h4>
              <ol className="timeline">
                {t.timeline.map((e, i) => (
                  <li key={i}>
                    <span className="muted small">{time(e.ts)}</span>
                    <span>{e.text}</span>
                  </li>
                ))}
              </ol>
            </div>
            <dl className="calc trade-nums">
              <dt>Leverage</dt>
              <dd>
                {num(t.leverage) !== null ? `${fmt(t.leverage, 0)}x` : "—"}
              </dd>
              <dt>Margin</dt>
              <dd>{fmt(t.margin)} USD</dd>
              <dt>Stop-loss / TP</dt>
              <dd>
                {price(t.stop_loss)} / {price(t.take_profit)}
              </dd>
              <dt>Best / worst price</dt>
              <dd>
                {price(t.best_price)} / {price(t.worst_price)}
              </dd>
              <dt>Gross PnL</dt>
              <dd className={pnlClass(t.pnl)}>{signed(t.pnl)} USD</dd>
              <dt>Fees (est.)</dt>
              <dd>{fmt(t.fees_est, 4)} USD</dd>
            </dl>
          </div>
          <TradeAnalysis tradeKey={t.key} />
          <NoteEditor t={t} onSaved={onSaved} />
          <p className="small">
            <Link to={`/trade/${encodeURIComponent(t.symbol)}`}>
              Open {t.symbol} on the chart →
            </Link>
          </p>
        </div>
      )}
    </section>
  );
}

const QUICK_TAGS = [
  "followed plan",
  "early exit",
  "late entry",
  "fomo",
  "news",
  "revenge",
  "a+ setup",
];

function NoteEditor({ t, onSaved }: { t: JournalTrade; onSaved: () => void }) {
  const [note, setNote] = useState(t.note?.note ?? "");
  const [tags, setTags] = useState<string[]>(t.note?.tags ?? []);
  const [rating, setRating] = useState<number | null>(t.note?.rating ?? null);
  const a = useAction();
  const toggle = (x: string) =>
    setTags((cur) =>
      cur.includes(x) ? cur.filter((y) => y !== x) : [...cur, x],
    );
  const save = () =>
    a.run(async () => {
      await put(`/journal/${encodeURIComponent(t.key)}/note`, {
        note,
        tags,
        rating,
      });
      toast("ok", "Journal note saved");
      onSaved();
    });
  return (
    <div className="note-editor">
      <h4>Your notes</h4>
      <textarea
        aria-label="Trade note"
        rows={3}
        placeholder="Why did you take it? What would you do differently?"
        value={note}
        onChange={(e) => setNote(e.target.value)}
      />
      <div className="tag-row">
        {[...new Set([...QUICK_TAGS, ...tags])].map((x) => (
          <button
            type="button"
            key={x}
            className={`tag ${tags.includes(x) ? "on" : ""}`}
            aria-pressed={tags.includes(x)}
            onClick={() => toggle(x)}
          >
            {x}
          </button>
        ))}
      </div>
      <div className="row">
        <span className="muted small">Rating</span>
        <span className="stars" role="radiogroup" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              type="button"
              key={n}
              role="radio"
              aria-checked={rating === n}
              aria-label={`${n} star${n > 1 ? "s" : ""}`}
              className={rating !== null && n <= rating ? "on" : ""}
              onClick={() => setRating(rating === n ? null : n)}
            >
              ★
            </button>
          ))}
        </span>
        <span className="spacer" />
        <button
          type="button"
          className="primary"
          disabled={a.busy}
          onClick={() => void save()}
        >
          Save note
        </button>
      </div>
      <ErrorText error={a.error} />
    </div>
  );
}
