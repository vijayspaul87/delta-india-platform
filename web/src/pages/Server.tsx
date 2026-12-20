import { useState } from "react";
import { put } from "../api";
import { Badge, Card, ErrorText, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useNow, useQuery } from "../hooks";
import { Link } from "../router";

interface ServerStatus {
  disk: { total_gb: number; free_gb: number; used_pct: number };
  memory: { total_gb: number; available_gb: number; available_pct: number };
  load: {
    cpus: number;
    load1: number;
    load5: number;
    load15: number;
    busy_pct: number;
    uptime_days: number | null;
  };
  database: { bytes: number; tables: { name: string; bytes: number }[] };
  redis: { used_bytes: number; peak_bytes: number };
  agents: Record<string, { ts: number } | null>;
  version: { head: string | null; checked_at: string | null };
  server: {
    renewal_date: string | null;
    provider: string;
    notes: string;
    days_left: number | null;
  };
  grafana: { url: string; up: boolean };
  alarms: { level: "critical" | "warning"; text: string }[];
}

/** 1536 -> "1.5 KB", 3.2e9 -> "3.0 GB". */
export function bytes(n: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${i === 0 ? v : v.toFixed(1)} ${units[i]}`;
}

function Meter({
  pct,
  warn,
  crit,
}: {
  pct: number;
  warn: number;
  crit: number;
}) {
  const cls = pct >= crit ? "crit" : pct >= warn ? "warn" : "ok";
  return (
    <div
      className={`meter ${cls}`}
      role="meter"
      aria-valuenow={pct}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <span style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
    </div>
  );
}

function Renewal({
  s,
  onSaved,
}: {
  s: ServerStatus["server"];
  onSaved: () => void;
}) {
  const [date, setDate] = useState(s.renewal_date ?? "");
  const [provider, setProvider] = useState(s.provider);
  const [notes, setNotes] = useState(s.notes);
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await put("/server/info", {
        renewal_date: date || null,
        provider,
        notes,
      });
      toast("ok", "Server renewal saved");
      onSaved();
    });
  const left = s.days_left;
  return (
    <Card title="Server renewal">
      <p>
        {left === null ? (
          <span className="muted">
            No renewal date set: you will not be reminded.
          </span>
        ) : (
          <Badge
            kind={left <= 7 ? "critical" : left <= 30 ? "important" : "ok"}
          >
            {left < 0 ? `overdue by ${-left} days` : `${left} days left`}
          </Badge>
        )}
      </p>
      <div className="row">
        <label>
          Renews on
          <input
            type="date"
            aria-label="Renewal date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </label>
        <label>
          Provider
          <input
            aria-label="Provider"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            placeholder="e.g. Hostinger"
          />
        </label>
      </div>
      <label>
        Notes
        <input
          aria-label="Notes"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          placeholder="plan, price, login link…"
        />
      </label>
      <div className="row">
        <button
          className="primary"
          disabled={a.busy}
          onClick={() => void save()}
        >
          Save
        </button>
      </div>
      <p className="small muted">
        Reminders go to Mattermost and your phone 30, 14, 7, 3 and 1 days
        before, and on the day.
      </p>
      <ErrorText error={a.error} />
    </Card>
  );
}

export function Server() {
  const q = useQuery<ServerStatus>("/server/status", { pollMs: 30_000 });
  const s = q.data;
  const nowMs = useNow(5000);
  const now = nowMs / 1000;
  return (
    <div className="grid">
      <Card title="Alarms">
        <ErrorText error={q.error} />
        {s &&
          (s.alarms.length ? (
            <ul className="list" data-testid="server-alarms">
              {s.alarms.map((a) => (
                <li key={a.text}>
                  <Badge
                    kind={a.level === "critical" ? "critical" : "important"}
                  >
                    {a.level.toUpperCase()}
                  </Badge>{" "}
                  {a.text}
                </li>
              ))}
            </ul>
          ) : (
            <p className="pos" data-testid="server-alarms">
              ✓ Nothing alarming: disk, memory, CPU, agents and renewal are
              fine.
            </p>
          ))}
      </Card>
      {s && (
        <>
          <Card title="Server">
            <dl className="server-dl">
              <dt>Disk</dt>
              <dd>
                <Meter pct={s.disk.used_pct} warn={80} crit={85} />
                {s.disk.used_pct}% used · <b>{s.disk.free_gb} GB free</b> of{" "}
                {s.disk.total_gb} GB
              </dd>
              <dt>Memory</dt>
              <dd>
                <Meter pct={100 - s.memory.available_pct} warn={85} crit={90} />
                {s.memory.available_gb} GB free of {s.memory.total_gb} GB (
                {s.memory.available_pct}% free)
              </dd>
              <dt>CPU</dt>
              <dd>
                <Meter pct={s.load.busy_pct} warn={80} crit={150} />
                {s.load.busy_pct}% busy (load {s.load.load1} / {s.load.load5} /{" "}
                {s.load.load15} on {s.load.cpus} cores)
              </dd>
              <dt>Up for</dt>
              <dd>{upFor(s.load.uptime_days)}</dd>
              <dt>Version</dt>
              <dd>
                <code>{s.version.head ?? "—"}</code>{" "}
                <Link to="/settings/deploy">Deployments →</Link>
              </dd>
            </dl>
          </Card>
          <Card title="Database">
            <p>
              Postgres: <b>{bytes(s.database.bytes)}</b> · Redis:{" "}
              {bytes(s.redis.used_bytes)} (peak {bytes(s.redis.peak_bytes)})
            </p>
            <table>
              <thead>
                <tr>
                  <th>Largest tables</th>
                  <th className="num">Size</th>
                </tr>
              </thead>
              <tbody>
                {s.database.tables.map((t) => (
                  <tr key={t.name}>
                    <td>{t.name}</td>
                    <td className="num">{bytes(t.bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small muted">
              Old ticks and order-book snapshots are trimmed automatically;
              candles are kept (compressed).
            </p>
          </Card>
          <Card title="Agents">
            <ul className="list">
              {Object.entries(s.agents).map(([name, h]) => (
                <li key={name}>
                  {h ? (
                    <span className="pos">●</span>
                  ) : (
                    <span className="neg">●</span>
                  )}{" "}
                  {name}{" "}
                  <span className="small muted">
                    {h
                      ? `checked ${Math.max(0, Math.round(now - h.ts))}s ago`
                      : "not reporting"}
                  </span>
                </li>
              ))}
            </ul>
          </Card>
          <Renewal
            key={`${s.server.renewal_date}-${s.server.provider}`}
            s={s.server}
            onSaved={q.reload}
          />
          <Card title="Grafana (charts of the server over time)">
            {s.grafana.up ? (
              <>
                <p>
                  Grafana is running: dashboards of CPU, memory, disk, the
                  database, Redis and every agent over time.
                </p>
                <a
                  className="button primary"
                  href={s.grafana.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open Grafana ↗
                </a>
                <p className="small muted">
                  Opens in a new tab ({s.grafana.url}).
                </p>
              </>
            ) : (
              <>
                <p className="muted">
                  Grafana is not running on the server yet. To turn it on
                  (once):
                </p>
                <ol className="small wrap-any">
                  <li>
                    On the server, as tradearena, add to <code>.env</code>:{" "}
                    <code>GRAFANA_ADMIN_PASSWORD=</code> + a long password (
                    <code>openssl rand -base64 24</code>) and{" "}
                    <code>
                      GRAFANA_ROOT_URL=https://grafana.tradearena.co.in
                    </code>{" "}
                    and <code>GRAFANA_COOKIE_SECURE=true</code>.
                  </li>
                  <li>
                    Run <code>bash scripts/server.sh up</code>.
                  </li>
                  <li>
                    Cloudflare Zero Trust → Access → Applications: add{" "}
                    <code>grafana.tradearena.co.in</code> with your email (the
                    tunnel route already exists).
                  </li>
                </ol>
                <p className="small muted">
                  Then this card shows an Open Grafana button. User: admin.
                </p>
              </>
            )}
          </Card>
          <p className="small muted">
            Updated {time(new Date(nowMs).toISOString())} · refreshes every 30
            s.
          </p>
        </>
      )}
    </div>
  );
}

/** "3.2 days", or hours when under a day ("0 days" read as if it had just crashed). */
export function upFor(days: number | null | undefined): string {
  if (days == null) return "—";
  if (days >= 1) return `${days} days`;
  const h = Math.round(days * 24);
  return h < 1 ? "under an hour" : `${h} h`;
}
