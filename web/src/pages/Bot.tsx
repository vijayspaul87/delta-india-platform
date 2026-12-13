import type { Dec } from "../api";
import { Badge, Card, Empty, ErrorText } from "../components/ui";
import { fmt, time } from "../format";
import { useQuery } from "../hooks";
import { Link } from "../router";

export type BotMode = "off" | "paper" | "live";

export interface BotTrade {
  id: number;
  mode: "paper" | "live";
  symbol: string;
  side: "buy" | "sell";
  size: number;
  entry: Dec;
  stop_loss: Dec;
  take_profit: Dec;
  risk_usd: Dec;
  opened_at: string;
  closed_at: string | null;
  exit_price: Dec;
  result: "tp" | "sl" | "closed" | "refused" | null;
  pnl_usd: Dec;
  fees_usd: Dec;
  note: string | null;
}
interface ModeStats {
  today: number;
  today_pnl: Dec;
  closed: number;
  wins: number;
  total_pnl: Dec;
}
export interface BotStatus {
  config: { mode: BotMode; risk_usd: Dec; max_trades_day: number; updated_by: string; updated_at: string };
  paper: ModeStats;
  live: ModeStats;
  open: BotTrade[];
  trades: BotTrade[];
}

const MODE: Record<BotMode, { kind: string; label: string; hint: string }> = {
  off: { kind: "", label: "OFF", hint: "The bot takes no trades." },
  paper: { kind: "info", label: "PAPER", hint: "Simulated on live prices. No orders are sent, your account is untouched." },
  live: { kind: "critical", label: "LIVE", hint: "Real orders on Delta, through Risk. Real money." },
};

/** A PAPER (blue) or LIVE (red) badge. */
export function ModeBadge({ mode }: { mode: BotMode | "paper" | "live" }) {
  return <Badge kind={MODE[mode].kind}>{MODE[mode].label}</Badge>;
}

const usd = (v: Dec | undefined) => {
  const n = Number(v ?? 0);
  return `${n >= 0 ? "+" : "−"}$${Math.abs(n).toFixed(2)}`;
};
const pnlCls = (v: Dec | undefined) => (Number(v ?? 0) > 0 ? "pos" : Number(v ?? 0) < 0 ? "neg" : "");

/** Win rate as "60%" or "—". */
export function winRate(s: { closed: number; wins: number }): string {
  return s.closed ? `${Math.round((s.wins / s.closed) * 100)}%` : "—";
}

function Stats({ title, s, max }: { title: string; s: ModeStats; max: number }) {
  return (
    <dl className="bot-stats">
      <dt>{title} today</dt>
      <dd>
        {s.today} of {max} trades · <span className={pnlCls(s.today_pnl)}>{usd(s.today_pnl)}</span>
      </dd>
      <dt>{title} all time</dt>
      <dd>
        {s.closed} closed · win {winRate(s)} · <span className={pnlCls(s.total_pnl)}>{usd(s.total_pnl)}</span>
      </dd>
    </dl>
  );
}

/** Dashboard: the bot's mode, today and the open trade. */
export function BotCard() {
  const q = useQuery<BotStatus>("/bot?limit=1", { pollMs: 30_000 });
  const b = q.data;
  return (
    <Card title="Auto-trading bot" actions={<Link to="/bot">Details →</Link>}>
      <ErrorText error={q.error} />
      {b && (
        <>
          <p className={`bot-banner ${b.config.mode}`}>
            <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
          </p>
          <Stats title={b.config.mode === "live" ? "Live" : "Paper"} s={b.config.mode === "live" ? b.live : b.paper} max={b.config.max_trades_day} />
          {b.open.map((t) => (
            <p key={t.id} className="small">
              <ModeBadge mode={t.mode} /> open: {t.side === "buy" ? "LONG" : "SHORT"} {t.size} {t.symbol} @ {fmt(t.entry)}
            </p>
          ))}
        </>
      )}
    </Card>
  );
}

export function BotPage() {
  const q = useQuery<BotStatus>("/bot?limit=200", { pollMs: 30_000 });
  const b = q.data;
  return (
    <div className="grid">
      <Card title="Auto-trading bot">
        <ErrorText error={q.error} />
        {b && (
          <>
            <p className={`bot-banner big ${b.config.mode}`}>
              <ModeBadge mode={b.config.mode} /> {MODE[b.config.mode].hint}
            </p>
            <p className="small muted">
              Caps: ${fmt(b.config.risk_usd)} risk per trade · {b.config.max_trades_day} trades a day · confirmed (READY) entries · one
              trade per symbol · your Risk page daily loss · nothing while the kill switch is on. Strategy: trend-following
              pullback (1h + 4h trend, entry on the 3m EMA 20). Changed {time(b.config.updated_at)} by {b.config.updated_by}.
            </p>
            <Stats title="Paper" s={b.paper} max={b.config.max_trades_day} />
            <Stats title="Live" s={b.live} max={b.config.max_trades_day} />
            <p className="small muted">
              Change it from Mattermost: /bot off · /bot paper · /bot live (code) · /bot risk N · /bot trades N.
            </p>
          </>
        )}
      </Card>
      <Card title="Trades">
        {b?.trades.length ? (
          <div className="scroll">
            <table data-testid="bot-trades">
              <thead>
                <tr>
                  <th>Opened</th>
                  <th />
                  <th>Trade</th>
                  <th className="num">Entry</th>
                  <th className="num">SL / TP</th>
                  <th>Result</th>
                  <th className="num">PnL</th>
                </tr>
              </thead>
              <tbody>
                {b.trades.map((t) => (
                  <tr key={t.id}>
                    <td className="small">{time(t.opened_at)}</td>
                    <td>
                      <ModeBadge mode={t.mode} />
                    </td>
                    <td>
                      <span className={t.side === "buy" ? "pos" : "neg"}>{t.side === "buy" ? "LONG" : "SHORT"}</span> {t.size}{" "}
                      {t.symbol}
                    </td>
                    <td className="num">{fmt(t.entry)}</td>
                    <td className="num small">
                      {fmt(t.stop_loss)} / {fmt(t.take_profit)}
                    </td>
                    <td className="small">
                      {t.result === null ? "open" : { tp: "take-profit", sl: "stop-loss", closed: "closed", refused: "refused" }[t.result]}
                      {t.note ? ` · ${t.note}` : ""}
                    </td>
                    <td className={`num ${pnlCls(t.pnl_usd)}`}>{t.pnl_usd === null ? "—" : usd(t.pnl_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No bot trades yet.</Empty>
        )}
      </Card>
    </div>
  );
}
