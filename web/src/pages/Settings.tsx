import { useEffect, useState } from "react";
import {
  del,
  post,
  qs,
  type AlertRow,
  type AppConfig,
  type Device,
  type Me,
  type Passkey,
  type SessionRow,
} from "../api";
import { ClaudePlan } from "../components/ClaudePlan";
import { RupeeSettings } from "../components/RupeeSettings";
import { TextSizeCard } from "../components/TextSize";
import { SoundSettings } from "../components/SoundSettings";
import { StrongOnly } from "../components/StrongOnly";
import {
  Badge,
  Card,
  Empty,
  ErrorText,
  Modal,
  Tabs,
  toast,
} from "../components/ui";
import { deviceName, time } from "../format";
import { useAction, useQuery } from "../hooks";
import {
  currentSubscription,
  disablePush,
  enablePush,
  getPnl,
  type PnlMode,
  type PnlState,
  pnlLine,
  setPnlMode,
  pairLink,
  type Phone,
  phoneName,
  isStandalone,
  pushSupported,
} from "../push";
import { navigate } from "../router";
import { live } from "../stream";
import { passkeyRegister, passkeysSupported } from "../webauthn";
import { Deployments } from "./Deployments";
import { Webhooks } from "./Webhooks";

const TABS = [
  ["account", "Account & passkeys"],
  ["devices", "Devices & sessions"],
  ["alerts", "Alerts"],
  ["webhooks", "TradingView webhooks"],
  ["deploy", "Deployments"],
  ["ai", "Claude plan"],
] as const;

export function Settings({
  tab,
  cfg,
  onSignedOut,
}: {
  tab?: string;
  cfg: AppConfig;
  onSignedOut: () => void;
}) {
  const current = TABS.find(([t]) => t === tab)?.[0] ?? "account";
  return (
    <>
      <Tabs
        tabs={TABS}
        value={current}
        onChange={(t) => navigate(`/settings/${t}`)}
      />
      {current === "account" && <Account onSignedOut={onSignedOut} />}
      {current === "devices" && <Devices onSignedOut={onSignedOut} />}
      {current === "alerts" && <Alerts cfg={cfg} />}
      {current === "webhooks" && <Webhooks />}
      {current === "deploy" && <Deployments />}
      {current === "ai" && <ClaudePlan />}
    </>
  );
}

function Account({ onSignedOut }: { onSignedOut: () => void }) {
  const me = useQuery<Me>("/auth/me");
  const keys = useQuery<Passkey[]>("/auth/passkeys");
  const [name, setName] = useState("");
  const [removing, setRemoving] = useState<Passkey | null>(null);
  const a = useAction();
  const add = () =>
    a.run(async () => {
      await passkeyRegister(name.trim() || deviceName(navigator.userAgent));
      toast("ok", "Passkey added");
      setName("");
      keys.reload();
      me.reload();
    });
  const remove = (k: Passkey) =>
    a.run(async () => {
      await del(`/auth/passkeys/${encodeURIComponent(k.credential_id)}`);
      toast("ok", `Passkey "${k.name ?? "passkey"}" removed`);
      setRemoving(null);
      keys.reload();
    });
  const logout = () =>
    a.run(async () => {
      await post("/auth/logout");
      live.stop();
      onSignedOut();
    });
  return (
    <div className="grid">
      <Card title="Account">
        <ErrorText error={me.error} />
        {me.data && (
          <dl>
            <dt>User</dt>
            <dd>{me.data.user}</dd>
            <dt>Signed in with</dt>
            <dd>{me.data.method}</dd>
            <dt>Session started</dt>
            <dd>{time(me.data.created_at)}</dd>
            <dt>Recently confirmed</dt>
            <dd>
              {me.data.stepped_up
                ? "yes (sensitive actions allowed for a few minutes)"
                : "no"}
            </dd>
          </dl>
        )}
        <button onClick={() => void logout()} disabled={a.busy}>
          Sign out
        </button>
      </Card>
      <Card title="Passkeys">
        <p className="muted">
          A passkey signs you in and unlocks the app with Face ID, Touch ID,
          fingerprint or your device PIN. Adding or removing one asks you to
          confirm it's you.
        </p>
        {keys.data?.length ? (
          <ul className="list">
            {keys.data.map((k) => (
              <li key={k.credential_id}>
                <b>{k.name ?? "passkey"}</b>{" "}
                <span className="muted small">
                  added {time(k.created_at)} · last used {time(k.last_used_at)}
                </span>{" "}
                <button className="small danger" onClick={() => setRemoving(k)}>
                  Remove
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <Empty>No passkeys yet.</Empty>
        )}
        {passkeysSupported() ? (
          <div className="row">
            <input
              aria-label="Passkey name"
              placeholder={deviceName(navigator.userAgent)}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <button
              className="primary"
              onClick={() => void add()}
              disabled={a.busy}
            >
              Add a passkey on this device
            </button>
          </div>
        ) : (
          <p className="muted">This browser does not support passkeys.</p>
        )}
        <ErrorText error={a.error ?? keys.error} />
      </Card>
      {removing && (
        <Modal title="Remove passkey?" danger onClose={() => setRemoving(null)}>
          <p>
            “{removing.name ?? "passkey"}” will no longer sign in. Your
            authenticator app code still works.
          </p>
          <div className="row">
            <button
              className="danger"
              onClick={() => void remove(removing)}
              disabled={a.busy}
            >
              Remove
            </button>
            <button onClick={() => setRemoving(null)}>Cancel</button>
          </div>
          <ErrorText error={a.error} />
        </Modal>
      )}
      <TextSizeCard />
      <RupeeSettings />
    </div>
  );
}

function Devices({ onSignedOut }: { onSignedOut: () => void }) {
  const devices = useQuery<Device[]>("/auth/devices");
  const sessions = useQuery<SessionRow[]>("/auth/sessions");
  const a = useAction();
  const after = (r: { current: boolean }) => {
    if (r.current) {
      live.stop();
      onSignedOut();
    } else {
      devices.reload();
      sessions.reload();
    }
  };
  const revokeDevice = (d: Device) =>
    a.run(async () => {
      if (
        d.current &&
        !window.confirm(
          "This is the device you are using: you will be signed out and it cannot sign in again until re-enabled from the server shell. Continue?",
        )
      )
        return;
      after(await del<{ current: boolean }>(`/auth/devices/${d.id}`));
      toast("ok", "Device revoked");
    });
  const revokeSession = (s: SessionRow) =>
    a.run(async () => {
      after(await del<{ current: boolean }>(`/auth/sessions/${s.id}`));
      toast("ok", "Session ended");
    });
  return (
    <div className="grid">
      <Card title="Devices">
        <p className="muted">
          Revoking a device ends its sessions and blocks it from signing in
          (re-enable from the server shell: <code>admin enable-device ID</code>
          ). A sign-in from a new device sends a critical alert.
        </p>
        <ErrorText error={devices.error ?? a.error} />
        {devices.data?.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Device</th>
                  <th>Last seen</th>
                  <th>Last IP</th>
                  <th>First seen</th>
                  <th>Sessions</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {devices.data.map((d) => (
                  <tr key={d.id} data-testid={`device-${d.id}`}>
                    <td>{d.id}</td>
                    <td title={d.user_agent ?? ""}>
                      {deviceName(d.user_agent)}{" "}
                      {d.current && <Badge kind="ok">this device</Badge>}
                      {d.revoked && <Badge kind="critical">revoked</Badge>}
                    </td>
                    <td className="small">{time(d.last_seen)}</td>
                    <td className="small">{d.last_ip}</td>
                    <td className="small">{time(d.first_seen)}</td>
                    <td>{d.active_sessions}</td>
                    <td>
                      {!d.revoked && (
                        <button
                          className="small danger"
                          onClick={() => void revokeDevice(d)}
                          disabled={a.busy}
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No devices.</Empty>
        )}
      </Card>
      <Card title="Sessions">
        <ErrorText error={sessions.error} />
        {sessions.data?.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Method</th>
                  <th>Started</th>
                  <th>Last active</th>
                  <th>IP</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sessions.data.map((s) => (
                  <tr key={s.id}>
                    <td>
                      {deviceName(s.user_agent)}{" "}
                      {s.current && <Badge kind="ok">this session</Badge>}
                      {!s.active && <Badge kind="info">idle</Badge>}
                    </td>
                    <td>{s.auth_method}</td>
                    <td className="small">{time(s.created_at)}</td>
                    <td className="small">{time(s.last_seen)}</td>
                    <td className="small">{s.ip}</td>
                    <td>
                      <button
                        className="small danger"
                        onClick={() => void revokeSession(s)}
                        disabled={a.busy}
                      >
                        End
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No sessions.</Empty>
        )}
      </Card>
    </div>
  );
}

const ROUTING: [string, string, string][] = [
  ["info", "Mattermost", "fills"],
  [
    "important",
    "+ Web Push + ntfy (high)",
    "position opened/closed, risk reject, order failed, agent recovered",
  ],
  [
    "critical",
    "+ ntfy urgent",
    "kill switch, liquidation risk, reconciliation mismatch, agent down, new-device login",
  ],
];

/** P&L on this phone's lock screen: one quiet notification that updates itself every few
 * minutes while positions are open (off by default; amounts only if chosen). */
function PnlLockScreen() {
  const [st, setSt] = useState<PnlState | null>(null);
  const a = useAction();
  useEffect(() => {
    const load = () => void getPnl().then(setSt, () => undefined);
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  if (!st?.mode) return null;
  const save = (m: PnlMode) =>
    void a.run(async () => {
      await setPnlMode(m);
      setSt({ mode: m, open: st.open });
      toast("ok", m === "off" ? "P&L off the lock screen" : "P&L on its way: lock the phone and look");
    });
  return (
    <div data-testid="pnl-lock">
      <div className="row">
        <label>
          P&amp;L on the lock screen{" "}
          <select
            aria-label="P&L on the lock screen"
            value={st.mode}
            disabled={a.busy}
            onChange={(e) => save(e.target.value as PnlMode)}
          >
            <option value="off">Off</option>
            <option value="sign">Profit / loss only (no amounts)</option>
            <option value="amounts">With amounts</option>
          </select>
        </label>
        {st.mode !== "off" && (
          <button disabled={a.busy} onClick={() => save(st.mode as PnlMode)}>
            Send it now
          </button>
        )}
      </div>
      <p className={st.error ? "warn small" : "muted small"}>{pnlLine(st, time)}</p>
      {st.mode !== "off" && (
        <p className="muted small">
          In the pull-down list but not on the lock screen? Then the phone hides
          it: allow lock-screen notifications for TradeArena (or Chrome) in the
          phone&apos;s settings, and don&apos;t hide silent ones.
        </p>
      )}
    </div>
  );
}

/** The small Android app that shows the P&L second by second on the lock screen (android/). */
function PhoneApp() {
  const phones = useQuery<Phone[]>("/phones");
  const [link, setLink] = useState("");
  const a = useAction();
  const android = /Android/.test(navigator.userAgent);
  const connect = () =>
    void a.run(async () => {
      const p = await post<{ url: string; token: string }>("/phones", { name: phoneName(navigator.userAgent) });
      setLink(pairLink(p.url, p.token));
      void phones.reload();
    });
  const remove = (id: string) =>
    void a.run(async () => {
      await del(`/phones/${id}`);
      setLink("");
      void phones.reload();
    });
  return (
    <div data-testid="phone-app">
      <h4>Live P&amp;L app (Android)</h4>
      <p className="muted small">
        Each open symbol and its P&amp;L after fees, green or red, every second
        on the lock screen and as a widget. It can only read that, never trade.
      </p>
      {android ? (
        <div className="row">
          <a className="button" href="/app/tradearena-live.apk" download>
            1. Get the app
          </a>
          {link ? (
            <a className="button primary" href={link}>
              3. Open it and connect
            </a>
          ) : (
            <button disabled={a.busy} onClick={connect}>
              2. Connect this phone
            </button>
          )}
        </div>
      ) : (
        <p className="small">Open this page on the Android phone to set it up.</p>
      )}
      {(phones.data ?? []).map((p) => (
        <p key={p.id} className="small">
          <b>{p.name}</b>:{" "}
          {p.last_seen_at ? `last connected ${time(p.last_seen_at)}` : "never connected yet"}{" "}
          <button disabled={a.busy} onClick={() => remove(p.id)}>
            Remove
          </button>
        </p>
      ))}
    </div>
  );
}

function Alerts({ cfg }: { cfg: AppConfig }) {
  const [severity, setSeverity] = useState("");
  const history = useQuery<AlertRow[]>(
    `/alerts${qs({ severity, limit: 300 })}`,
    { topics: ["alerts"] },
  );
  const [subscribed, setSubscribed] = useState<boolean | null>(null);
  const [testSev, setTestSev] = useState("important");
  const a = useAction();
  useEffect(() => {
    currentSubscription()
      .then((s) => setSubscribed(!!s))
      .catch(() => setSubscribed(false));
  }, []);
  const toggle = () =>
    a.run(async () => {
      const msg = subscribed ? await disablePush() : await enablePush();
      toast("info", msg);
      setSubscribed(!!(await currentSubscription()));
    });
  const test = () =>
    a.run(async () => {
      await post("/push/test", { severity: testSev });
      toast("ok", `Test ${testSev} alert queued`);
    });
  const ios = /iPhone|iPad/.test(navigator.userAgent);
  return (
    <div className="grid">
      <Card title="Alerts on this device">
        {!cfg.web_push && (
          <p className="warn">
            Web Push is not configured on the server (VAPID keys missing in
            .env).
          </p>
        )}
        {pushSupported() ? (
          <p>
            Web Push here:{" "}
            <b data-testid="push-state">
              {subscribed === null ? "…" : subscribed ? "on" : "off"}
            </b>{" "}
            <button
              onClick={() => void toggle()}
              disabled={a.busy || !cfg.web_push}
            >
              {subscribed ? "Turn off" : "Turn on"}
            </button>
          </p>
        ) : (
          <p className="warn">
            Web Push is not available in this browser
            {ios && !isStandalone()
              ? ": on iPhone/iPad (iOS 16.4+) add this app to the Home Screen (Share → Add to Home Screen) and open it from there."
              : "."}
          </p>
        )}
        <p className="muted small">
          Lock-screen notifications show a summary only; details are in the
          history below.
        </p>
        {subscribed && <PnlLockScreen />}
        <PhoneApp />
        <div className="row">
          <select
            aria-label="Test severity"
            value={testSev}
            onChange={(e) => setTestSev(e.target.value)}
          >
            <option>info</option>
            <option>important</option>
            <option>critical</option>
          </select>
          <button onClick={() => void test()} disabled={a.busy}>
            Send test alert
          </button>
        </div>
        <ErrorText error={a.error} />
      </Card>
      <StrongOnly />
      <SoundSettings />
      <Card title="Routing (server settings)">
        <table>
          <thead>
            <tr>
              <th>Severity</th>
              <th>Channels</th>
              <th>Examples</th>
            </tr>
          </thead>
          <tbody>
            {ROUTING.map(([s, ch, ex]) => (
              <tr key={s}>
                <td>
                  <Badge kind={s}>{s}</Badge>
                </td>
                <td>{ch}</td>
                <td className="small">{ex}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">
          Channels are configured in the server's .env (MATTERMOST_WEBHOOK_URL,
          NTFY_TOPIC, VAPID keys, HEALTHCHECKS_URL). Each device chooses Web
          Push above.
        </p>
      </Card>
      <Card title="Alert history">
        <select
          aria-label="Severity filter"
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
        >
          <option value="">all severities</option>
          <option>info</option>
          <option>important</option>
          <option>critical</option>
        </select>
        <ErrorText error={history.error} />
        {history.data?.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Severity</th>
                  <th>Alert</th>
                  <th>Delivery</th>
                </tr>
              </thead>
              <tbody>
                {history.data.map((r) => (
                  <tr key={r.id}>
                    <td className="small">{time(r.ts)}</td>
                    <td>
                      <Badge kind={r.severity}>{r.severity}</Badge>
                    </td>
                    <td>
                      <b>{r.title}</b>
                      {r.body && (
                        <div className="small muted pre">{r.body}</div>
                      )}
                    </td>
                    <td className="small">
                      {Object.entries(r.channels ?? {}).map(([ch, res]) => (
                        <div key={ch}>
                          {ch}:{" "}
                          <span
                            className={
                              String(res).startsWith("sent")
                                ? "pos"
                                : String(res).startsWith("skipped")
                                  ? "muted"
                                  : "neg"
                            }
                          >
                            {String(res)}
                          </span>
                        </div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No alerts.</Empty>
        )}
      </Card>
    </div>
  );
}
