import { useState } from "react";
import { del, patch, post, type Product } from "../api";
import { Badge, Card, Empty, ErrorText, Modal, toast } from "../components/ui";
import { time } from "../format";
import { useAction, useQuery } from "../hooks";

export interface Webhook {
  id: string;
  name: string;
  source: string;
  symbols: string[];
  max_size: number;
  max_position: number | null;
  cooldown_s: number;
  enabled: boolean;
  created_at: string;
  last_used_at: string | null;
  url: string;
}

interface WebhookList {
  webhooks: Webhook[];
  allowed_ips: string;
  rate_per_min: number;
  public: boolean;
}

interface Created extends Webhook {
  secret: string;
  message_example: Record<string, unknown>;
}

interface Delivery {
  id: number;
  received_at: string;
  ip: string | null;
  accepted: boolean;
  reason: string | null;
  intent_id: string | null;
  intent_status: string | null;
  reject_reason: string | null;
  payload: Record<string, unknown> | null;
}

/** The alert message to paste into TradingView. Kept on one line per field so it reads well. */
export function messageText(example: Record<string, unknown>): string {
  return JSON.stringify(example, null, 2);
}

/** What a delivered message asked for, in a few words. */
export function describe(p: Record<string, unknown> | null): string {
  if (!p) return "";
  if ("text" in p) return String(p.text).slice(0, 60);
  if (p.action === "ping") return `ping ${String(p.symbol ?? "")} (test)`;
  if (p.action === "long" || p.action === "short") return `${p.action} ${String(p.size ?? "")} ${String(p.symbol ?? "")}`;
  const trade = p.action === "buy" || p.action === "sell";
  const bits = [
    p.action,
    trade ? p.size : p.action === "close" && p.percent ? `${String(p.percent)}%` : "",
    p.symbol,
    trade && p.type === "limit" ? `@ ${String(p.price)}` : "",
  ];
  return bits.filter((b) => b !== undefined && b !== null && b !== "").join(" ");
}

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast("ok", `${what} copied`);
  } catch {
    toast("error", "Copy failed: select the text and copy it by hand");
  }
}

function Secret({ hook, onClose }: { hook: Created; onClose: () => void }) {
  const msg = messageText(hook.message_example);
  return (
    <Modal title={`Webhook "${hook.name}" ready`} onClose={onClose}>
      <p className="warn">The secret is shown only now. If you lose it, make a new one (New secret).</p>
      <label>
        Webhook URL (TradingView alert → Notifications → Webhook URL)
        <div className="row">
          <input readOnly value={hook.url} data-testid="webhook-url" onFocus={(e) => e.currentTarget.select()} />
          <button onClick={() => void copy(hook.url, "URL")}>Copy</button>
        </div>
      </label>
      <label>
        Message (TradingView alert → Message)
        <pre className="mono" data-testid="webhook-message">
          {msg}
        </pre>
      </label>
      <div className="row">
        <button onClick={() => void copy(msg, "Message")}>Copy message</button>
        <button className="primary" onClick={onClose}>
          Done
        </button>
      </div>
      <p className="muted small">
        <code>size</code> is in Delta contracts (not TradingView units) and at most {hook.max_size}. Keep{" "}
        <code>id</code>: it stops a repeated alert from making a second order.
      </p>
    </Modal>
  );
}

function Deliveries({ hook }: { hook: Webhook }) {
  const q = useQuery<Delivery[]>(`/webhooks/${hook.id}/deliveries?limit=50`, { topics: ["orders"], pollMs: 15_000 });
  return (
    <div className="scroll">
      <ErrorText error={q.error} />
      {q.data?.length ? (
        <table data-testid={`deliveries-${hook.name}`}>
          <thead>
            <tr>
              <th>Time</th>
              <th>Message</th>
              <th>Result</th>
              <th>Order</th>
              <th>IP</th>
            </tr>
          </thead>
          <tbody>
            {q.data.map((d) => (
              <tr key={d.id}>
                <td className="small">{time(d.received_at)}</td>
                <td>{describe(d.payload)}</td>
                <td>
                  {d.accepted ? <Badge kind="ok">accepted</Badge> : <Badge kind="critical">refused</Badge>}{" "}
                  <span className="small">{d.reason}</span>
                </td>
                <td className="small">
                  {d.intent_status ?? ""}
                  {d.reject_reason ? `: ${d.reject_reason}` : ""}
                </td>
                <td className="small">{d.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Empty>No deliveries yet.</Empty>
      )}
    </div>
  );
}

export function Webhooks() {
  const q = useQuery<WebhookList>("/webhooks");
  const products = useQuery<Product[]>("/market/products");
  const [name, setName] = useState("");
  const [symbols, setSymbols] = useState<string[]>([]);
  const [maxSize, setMaxSize] = useState("1");
  const [maxPos, setMaxPos] = useState("1");
  const [cooldown, setCooldown] = useState("60");
  const [editing, setEditing] = useState<Webhook | null>(null);
  const [created, setCreated] = useState<Created | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Webhook | null>(null);
  const a = useAction();
  const streamed = (products.data ?? []).filter((p) => p.streamed);
  const toggleSym = (s: string) => setSymbols((xs) => (xs.includes(s) ? xs.filter((x) => x !== s) : [...xs, s]));

  const create = () =>
    a.run(async () => {
      const h = await post<Created>("/webhooks", {
        name: name.trim(),
        symbols,
        max_size: Number(maxSize),
        max_position: Number(maxPos),
        cooldown_s: Number(cooldown),
      });
      setCreated(h);
      setName("");
      setSymbols([]);
      q.reload();
    });
  const setEnabled = (h: Webhook, enabled: boolean) =>
    a.run(async () => {
      await patch(`/webhooks/${h.id}`, { enabled });
      toast("ok", `Webhook ${h.name} ${enabled ? "enabled" : "disabled"}`);
      q.reload();
    });
  const rotate = (h: Webhook) =>
    a.run(async () => {
      if (!window.confirm(`Make a new secret for ${h.name}? TradingView alerts with the old one stop working.`)) return;
      setCreated(await post<Created>(`/webhooks/${h.id}/rotate`));
    });
  const remove = (h: Webhook) =>
    a.run(async () => {
      await del(`/webhooks/${h.id}`);
      toast("ok", `Webhook ${h.name} deleted`);
      setDeleting(null);
      q.reload();
    });

  const data = q.data;
  return (
    <div className="grid">
      <Card title="TradingView webhooks">
        <p className="muted">
          A TradingView alert can place, close or cancel orders here. Each order still goes through the risk checks and
          the kill switch. A webhook can only trade the symbols you pick, up to its max size per order, and at most{" "}
          {data?.rate_per_min ?? "…"} orders a minute. Only TradingView's servers are accepted (
          <code>{data?.allowed_ips ?? "…"}</code>).
        </p>
        {data && !data.public && (
          <p className="warn" data-testid="webhook-local-warning">
            This app runs on a local address, which TradingView cannot reach. Set up the Cloudflare Tunnel first
            (docs/tradingview-webhooks.md); the URL then uses your domain.
          </p>
        )}
        <ErrorText error={q.error ?? a.error} />
        {data?.webhooks.length ? (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Symbols</th>
                  <th>Max size</th>
                  <th>Max position</th>
                  <th>Cooldown</th>
                  <th>Status</th>
                  <th>Last used</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.webhooks.map((h) => (
                  <tr key={h.id} data-testid={`webhook-${h.name}`}>
                    <td>{h.name}</td>
                    <td>{h.symbols.join(", ")}</td>
                    <td>{h.max_size}</td>
                    <td>{h.max_position ?? h.max_size}</td>
                    <td>{h.cooldown_s ? `${h.cooldown_s}s` : "off"}</td>
                    <td>{h.enabled ? <Badge kind="ok">on</Badge> : <Badge kind="critical">off</Badge>}</td>
                    <td className="small">{h.last_used_at ? time(h.last_used_at) : "never"}</td>
                    <td className="row">
                      <button className="small" onClick={() => setOpen(open === h.id ? null : h.id)}>
                        {open === h.id ? "Hide log" : "Log"}
                      </button>
                      <button className="small" onClick={() => void copy(h.url, "URL")}>
                        Copy URL
                      </button>
                      {h.enabled ? (
                        <button className="small danger" onClick={() => void setEnabled(h, false)} disabled={a.busy}>
                          Turn off
                        </button>
                      ) : (
                        <button className="small" onClick={() => void setEnabled(h, true)} disabled={a.busy}>
                          Turn on
                        </button>
                      )}
                      <button className="small" onClick={() => setEditing(h)} disabled={a.busy}>
                        Edit limits
                      </button>
                      <button className="small" onClick={() => void rotate(h)} disabled={a.busy}>
                        New secret
                      </button>
                      <button className="small danger" onClick={() => setDeleting(h)} disabled={a.busy}>
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>No webhooks yet.</Empty>
        )}
        {data?.webhooks
          .filter((h) => h.id === open)
          .map((h) => (
            <div key={h.id}>
              <h4>Recent deliveries: {h.name}</h4>
              <Deliveries hook={h} />
            </div>
          ))}
      </Card>
      <Card title="New webhook">
        <p className="muted small">Asks you to confirm it's you. Turning a webhook off never does.</p>
        <label>
          Name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. tv-btc-trend"
            maxLength={40}
            aria-label="Webhook name"
          />
        </label>
        <fieldset>
          <legend>Symbols it may trade</legend>
          {streamed.map((p) => (
            <label key={p.symbol} className="check">
              <input type="checkbox" checked={symbols.includes(p.symbol)} onChange={() => toggleSym(p.symbol)} />{" "}
              {p.symbol}
            </label>
          ))}
        </fieldset>
        <label>
          Max size per order (contracts)
          <input
            type="number"
            min={1}
            step={1}
            value={maxSize}
            onChange={(e) => setMaxSize(e.target.value)}
            aria-label="Max size per order"
          />
        </label>
        <label>
          Max position (contracts, all its orders together)
          <input
            type="number"
            min={1}
            step={1}
            value={maxPos}
            onChange={(e) => setMaxPos(e.target.value)}
            aria-label="Max position"
          />
        </label>
        <label>
          Cooldown between entries (seconds, 0 = off)
          <input
            type="number"
            min={0}
            step={10}
            value={cooldown}
            onChange={(e) => setCooldown(e.target.value)}
            aria-label="Cooldown"
          />
        </label>
        <p className="muted small">
          Guards against an alert firing again and again: a buy or sell that would take the position past the max is
          refused, and so is a second entry within the cooldown. Closes and cancels always go through.
        </p>
        <button
          className="primary"
          onClick={() => void create()}
          disabled={a.busy || !name.trim() || !symbols.length || !(Number(maxSize) >= 1) || !(Number(maxPos) >= 1)}
        >
          Create webhook
        </button>
      </Card>
      {created && <Secret hook={created} onClose={() => setCreated(null)} />}
      {editing && (
        <EditLimits
          hook={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            q.reload();
          }}
        />
      )}
      {deleting && (
        <Modal title={`Delete webhook ${deleting.name}?`} danger onClose={() => setDeleting(null)}>
          <p>TradingView alerts using it will be refused. Open orders it placed are not touched.</p>
          <div className="row">
            <button className="danger" onClick={() => void remove(deleting)} disabled={a.busy}>
              Delete
            </button>
            <button onClick={() => setDeleting(null)}>Cancel</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function EditLimits({ hook, onClose, onSaved }: { hook: Webhook; onClose: () => void; onSaved: () => void }) {
  const [maxSize, setMaxSize] = useState(String(hook.max_size));
  const [maxPos, setMaxPos] = useState(String(hook.max_position ?? hook.max_size));
  const [cooldown, setCooldown] = useState(String(hook.cooldown_s));
  const a = useAction();
  const save = () =>
    a.run(async () => {
      await patch(`/webhooks/${hook.id}`, {
        max_size: Number(maxSize),
        max_position: Number(maxPos),
        cooldown_s: Number(cooldown),
      });
      toast("ok", `Webhook ${hook.name}: limits saved`);
      onSaved();
    });
  return (
    <Modal title={`Limits · ${hook.name}`} onClose={onClose}>
      <label>
        Max size per order (contracts)
        <input type="number" min={1} value={maxSize} onChange={(e) => setMaxSize(e.target.value)} aria-label="Edit max size" />
      </label>
      <label>
        Max position (contracts)
        <input type="number" min={1} value={maxPos} onChange={(e) => setMaxPos(e.target.value)} aria-label="Edit max position" />
      </label>
      <label>
        Cooldown between entries (seconds, 0 = off)
        <input type="number" min={0} value={cooldown} onChange={(e) => setCooldown(e.target.value)} aria-label="Edit cooldown" />
      </label>
      <ErrorText error={a.error} />
      <div className="row">
        <button className="primary" onClick={() => void save()} disabled={a.busy}>
          Save
        </button>
        <button onClick={onClose}>Cancel</button>
      </div>
      <p className="muted small">Saving asks you to confirm it's you.</p>
    </Modal>
  );
}
