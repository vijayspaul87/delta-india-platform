// Typed client for the control API (same origin, cookies only: no tokens in JS storage).
//
// - Every change carries an Idempotency-Key. If the API answers 403 step_up_required, the
//   registered step-up handler asks for a code or passkey and the request is retried with the
//   SAME key, so an order can never be placed twice by the retry.
// - A 401 triggers one renewal (rotating refresh cookie) and a retry. Only the server saying the
//   login is over shows the login screen: a dropped connection or a restarting server does not.
// - The app's open tabs share the login, so they renew it one at a time: the server takes a
//   renewal used twice for a stolen one and ends the login everywhere.

export type Json = Record<string, unknown>;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | undefined;
  readonly body: unknown;

  constructor(status: number, code: string | undefined, message: string, body: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.body = body;
  }
}

/** Ask the user for a step-up (TOTP code or passkey). Resolves true if it succeeded. */
export type StepUpHandler = (reason: string) => Promise<boolean>;

let stepUpHandler: StepUpHandler | null = null;
let authLostHandler: (() => void) | null = null;
/** ok: the login is good; lost: the server says it is over; offline: no answer, try later */
export type LoginState = "ok" | "lost" | "offline";
let renewing: Promise<LoginState> | null = null;

export function setStepUpHandler(h: StepUpHandler | null): void {
  stepUpHandler = h;
}

export function setAuthLostHandler(h: (() => void) | null): void {
  authLostHandler = h;
}

export function newKey(): string {
  const c: Crypto = globalThis.crypto;
  if (typeof c.randomUUID === "function") return c.randomUUID();
  const b = new Uint8Array(16); // randomUUID needs a secure context (https or localhost)
  c.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

/** Normalise the API's error shapes into (code, message). HTTPException bodies are
 * {"detail": {"error", "detail"}}; validation errors are {"error", "detail": [...]}. */
export function parseError(status: number, body: unknown): { code?: string; message: string } {
  const top = (body && typeof body === "object" ? body : {}) as Json;
  const inner =
    top.detail && typeof top.detail === "object" && !Array.isArray(top.detail)
      ? (top.detail as Json)
      : top;
  const code = typeof inner.error === "string" ? inner.error : undefined;
  const d = inner.detail;
  let message: string;
  if (Array.isArray(d)) {
    message = d
      .map((e) => {
        const o = (e ?? {}) as Json;
        const loc = Array.isArray(o.loc) ? o.loc.filter((x) => x !== "body").join(".") : "";
        return loc ? `${loc}: ${String(o.msg)}` : String(o.msg ?? e);
      })
      .join("; ");
  } else if (typeof d === "string") {
    message = d;
  } else if (d && typeof d === "object") {
    message = JSON.stringify(d);
  } else {
    message = code ?? `HTTP ${status}`;
  }
  if (code && message !== code && !message.startsWith(code)) message = `${code}: ${message}`;
  return { code, message };
}

const NO_REFRESH = ["/auth/refresh", "/auth/login/totp", "/auth/passkey/login/"];

const stateOf = (r: Response): LoginState =>
  r.ok ? "ok" : r.status === 401 ? "lost" : "offline";

async function renewOnce(): Promise<LoginState> {
  // another tab may have renewed it while this one waited its turn
  const me = stateOf(await fetch("/auth/me", { credentials: "same-origin" }));
  if (me !== "lost") return me;
  return stateOf(
    await fetch("/auth/refresh", {
      method: "POST",
      credentials: "same-origin",
      keepalive: true, // a tab closed or reloaded meanwhile still keeps the renewed login
      headers: { "Idempotency-Key": newKey() },
    }),
  );
}

/** Check the login and renew it if needed, one tab at a time. */
export function renewLogin(): Promise<LoginState> {
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
  renewing ??= Promise.resolve(locks ? locks.request("ta.login", renewOnce) : renewOnce())
    .catch((): LoginState => "offline")
    .finally(() => {
      renewing = null;
    });
  return renewing;
}

export interface RequestOptions {
  idempotencyKey?: string;
  signal?: AbortSignal;
  /** Do not open the step-up prompt; throw instead. */
  noStepUp?: boolean;
}

export async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  opts: RequestOptions = {},
): Promise<T> {
  const key = method === "GET" ? undefined : (opts.idempotencyKey ?? newKey());
  let refreshed = false;
  let stepUps = 0;
  for (;;) {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (key) headers["Idempotency-Key"] = key;
    const r = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: opts.signal,
    });
    if (r.ok) {
      if (r.status === 204) return undefined as T;
      const ct = r.headers.get("content-type") ?? "";
      return (ct.includes("json") ? await r.json() : await r.text()) as T;
    }
    const data: unknown = await r.json().catch(() => ({}));
    const { code, message } = parseError(r.status, data);
    if (r.status === 401 && !refreshed && !NO_REFRESH.some((p) => path.startsWith(p))) {
      refreshed = true;
      const login = await renewLogin();
      if (login === "ok") continue;
      if (login === "offline")
        throw new ApiError(503, "offline", "The server did not answer. Trying again shortly.", data);
      authLostHandler?.();
    }
    if (r.status === 403 && code === "step_up_required" && !opts.noStepUp && stepUpHandler) {
      if (stepUps < 2) {
        stepUps += 1;
        if (await stepUpHandler(message)) continue; // same Idempotency-Key
        throw new ApiError(403, "step_up_cancelled", "Step-up cancelled: nothing was sent", data);
      }
    }
    throw new ApiError(r.status, code, message, data);
  }
}

export const get = <T>(path: string, opts?: RequestOptions) =>
  request<T>("GET", path, undefined, opts);
export const post = <T>(path: string, body?: unknown, opts?: RequestOptions) =>
  request<T>("POST", path, body, opts);
export const put = <T>(path: string, body?: unknown, opts?: RequestOptions) =>
  request<T>("PUT", path, body, opts);
export const patch = <T>(path: string, body?: unknown, opts?: RequestOptions) =>
  request<T>("PATCH", path, body, opts);
export const del = <T>(path: string, body?: unknown, opts?: RequestOptions) =>
  request<T>("DELETE", path, body, opts);

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

// ------------------------------------------------------------------ response types
// Money and size values are decimal strings (exact); convert with num() for display/maths.

export type Dec = string | number | null;

export interface Me {
  user: string;
  method: string;
  created_at: string;
  stepped_up: boolean;
  passkeys: number;
}

export interface AppConfig {
  env: string;
  symbols: string[];
  resolutions: string[];
  stored_resolutions?: string[];
  mark_candles: boolean;
  stepup_order_notional: number;
  stepup_min: number;
  session_idle_min: number;
  order_rate_per_min: number;
  web_push: boolean;
  usd_inr?: Dec | null;
}

export interface Product {
  id: number;
  symbol: string;
  description: string | null;
  contract_type: string | null;
  state: string | null;
  notional_type: string;
  tick_size: Dec;
  contract_value: Dec;
  contract_unit_currency: string | null;
  initial_margin_pct: Dec;
  maintenance_margin_pct: Dec;
  max_leverage: Dec;
  maker_commission_rate: Dec;
  taker_commission_rate: Dec;
  default_leverage: Dec;
  position_size_limit: number | null;
  settling_asset: string | null;
  quoting_asset: string | null;
  streamed: boolean;
}

export interface Quote {
  symbol: string;
  mark_price: Dec;
  mark_ts: string | null;
  mark_age_s: number | null;
  last_price: Dec;
  best_bid: Dec;
  best_ask: Dec;
  funding_rate: Dec;
  next_funding_at: string | null;
  change_24h_pct: Dec;
  high_24h?: Dec;
  low_24h?: Dec;
  volume_24h?: Dec;
  leverage: Dec;
  leverage_source: string;
  risk_max_leverage?: Dec;
  settling_asset?: string | null;
  available_margin?: Dec;
  equity?: Dec;
}

export interface Candle {
  time: number;
  open: Dec;
  high: Dec;
  low: Dec;
  close: Dec;
  volume: Dec;
}

export interface RiskCheck {
  check: string;
  ok: boolean;
  detail: string;
}

export interface Preview {
  /** now is one of your losing hours (Risk page): warn = confirm each order; block = refused */
  bad_hour?: { mode: "warn" | "block"; hour: number } | null;
  /** reward : risk of the target vs the stop, from the price the order fills at now */
  rr_now?: Dec | null;
  symbol: string;
  price: Dec;
  price_source: "order" | "mark";
  notional: Dec;
  leverage: Dec;
  leverage_source: string;
  max_leverage: Dec;
  margin: Dec;
  fee_rate: Dec;
  fee_role: string;
  fee: Dec;
  liquidation_price_approx: Dec;
  maintenance_margin_pct: Dec;
  step_up_required: boolean;
  stepped_up: boolean;
  stepup_threshold: number;
  risk: { approved: boolean; reason: string | null; checks: RiskCheck[] };
  note: string;
}

export interface IntentResult {
  intent_id: string;
  action: string;
  symbol: string | null;
  status: string;
  reject_reason: string | null;
  result: unknown;
  error: string | null;
  replayed: boolean;
}

export interface Position {
  symbol: string;
  product_id: number | null;
  size: Dec;
  entry_price: Dec;
  liquidation_price: Dec;
  margin: Dec;
  unrealized_pnl: Dec;
  realized_pnl: Dec;
  mark_price: Dec;
  updated_at: string;
  /** "Trail stop" is on for this position (its stop-loss follows the price) */
  trail?: boolean;
  /** "Part profit" is on (part of it closes early at +R); partial_done once taken */
  partial?: boolean;
  partial_done?: boolean;
}

export interface Order {
  id: number;
  client_order_id: string | null;
  origin: string;
  symbol: string;
  side: "buy" | "sell";
  order_type: string;
  stop_order_type: string | null;
  size: Dec;
  unfilled_size: Dec;
  limit_price: Dec;
  stop_price: Dec;
  reduce_only: boolean | null;
  post_only: boolean | null;
  time_in_force: string | null;
  state: string;
  created_at: string;
  updated_at: string;
  average_fill_price?: Dec;
  cancellation_reason?: string | null;
  paid_commission?: string | null;
  intent_id?: string | null;
}

export interface Fill {
  fill_id: string;
  ts: string;
  symbol: string;
  side: "buy" | "sell";
  size: Dec;
  price: Dec;
  role: string | null;
  reason: string | null;
  order_id: number | null;
  origin: string;
  order_type: string | null;
  fee_est: Dec;
  slippage: Dec;
  slippage_pct: Dec;
}

export interface ClosedPosition {
  symbol: string;
  side: "long" | "short";
  size: Dec;
  entry_price: Dec;
  exit_price: Dec;
  realized_pnl: Dec;
  opened_at: string;
  closed_at: string;
  duration_s: number;
  fills: number;
  funding: Dec;
}

export interface Intent {
  id: string;
  created_at: string;
  updated_at: string;
  origin: string;
  action: string;
  symbol: string | null;
  params: Json;
  status: string;
  reject_reason: string | null;
  error: string | null;
  result: unknown;
}

export interface Pnl {
  period: string;
  since: string;
  asset: string;
  equity_now: Dec;
  equity_start: Dec;
  equity_change: Dec;
  realized_pnl_gross: Dec;
  unrealized_pnl: Dec;
  closed_positions: number;
  wins: number;
  note: string;
}

export interface KillState {
  active: boolean;
  reason: string | null;
  changed_by?: string;
  changed_at?: string;
}

export interface AuditRow {
  id: number;
  ts: string;
  actor: string;
  action: string;
  target: string | null;
  before: unknown;
  after: unknown;
  details: Json | null;
}

export interface AlertRow {
  id: number;
  ts: string;
  severity: "info" | "important" | "critical";
  kind: string;
  title: string;
  body: string | null;
  channels: Record<string, string>;
}

export interface Device {
  id: number;
  user_agent: string | null;
  first_ip: string | null;
  last_ip: string | null;
  first_seen: string;
  last_seen: string;
  revoked: boolean;
  active_sessions: number;
  current: boolean;
}

export interface SessionRow {
  id: string;
  device_id: number | null;
  created_at: string;
  last_seen: string;
  auth_method: string;
  ip: string | null;
  user_agent: string | null;
  active: boolean;
  current: boolean;
}

export interface Passkey {
  credential_id: string;
  name: string | null;
  created_at: string;
  last_used_at: string | null;
}

export interface OlderCheck {
  verdict: "held" | "lost" | "fading" | "few" | "unknown";
  words: string;
  recent: { days: number | null; trades: number | null; avg_r: number | null };
  older: { days: number | null; trades: number | null; avg_r: number | null };
  ts: string | null;
  stale: boolean;
  real_money: boolean;
}

export interface Strategy {
  name: string;
  state: string;
  paused: boolean;
  params: Json;
  paper_params?: Json;
  paper_updated_at?: string;
  paper_updated_by?: string | null;
  updated_at: string;
  updated_by: string | null;
  description?: string | null;
  has_runner?: boolean;
  /** The live settings on older prices (engine/analysis/longcheck.py); null: no settings. */
  older?: OlderCheck | null;
  schema?: Json | null;
  run?: Json | null;
}

export type AgentHealth = Record<string, Json | null>;

export interface DeployCommit {
  sha: string;
  subject: string;
  author: string;
  date: string;
  ci?: "success" | "failure" | "pending" | "unknown";
}

export interface DeployRequest {
  id: number;
  kind: "deploy" | "rollback";
  target: string;
  when_flat: boolean;
  status: "pending" | "waiting_flat" | "running" | "done" | "failed" | "rolled_back" | "cancelled";
  requested_by: string;
  requested_at: string;
  previous: string | null;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
  log: string;
}

export interface DeployStatus {
  state: {
    head: string;
    origin_main: string;
    pending: DeployCommit[];
    recent: DeployCommit[];
    require_ci: boolean;
    fetch_error: string | null;
    checked_at: string;
    deployer_alive: boolean;
  } | null;
  requests: DeployRequest[];
  open_positions: number;
}

export type NewsTopic = "crypto" | "forex" | "world";

export interface EconEvent {
  id: string;
  title: string;
  country: string;
  at: string;
  impact: string;
  forecast: string;
  previous: string;
}

export interface NewsItem {
  id: string;
  source: string;
  topic: NewsTopic;
  title: string;
  link: string;
  summary: string;
  published_at: string;
  score: number;
  level: "notable" | "major";
  terms: string[];
  critical?: boolean;
}

/** Time Machine odds of a plan (POST /stats/odds). */
export interface Odds {
  replays: number;
  hours: number;
  rr: number;
  target_first: number;
  stop_first: number;
  neither: number;
  green: number;
  avg_r: number;
  verdict: string;
  text: string;
  history: { days: number; target: number; stop: number; neither: number; avg_r: number | null };
}
