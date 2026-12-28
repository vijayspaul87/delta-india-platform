// Web Push on this device. The service worker lives at /app/sw.js (scope /app/).
import { del, get, post, put } from "./api";
import { b64u } from "./webauthn";

export const SW_URL = "/app/sw.js";

export function pushSupported(): boolean {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

export function isStandalone(): boolean {
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  );
}

export async function registerWorker(): Promise<ServiceWorkerRegistration | undefined> {
  if (!("serviceWorker" in navigator)) return undefined;
  return navigator.serviceWorker.register(SW_URL, { scope: "/app/" });
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration("/app/");
  return (await reg?.pushManager.getSubscription()) ?? null;
}

export async function enablePush(): Promise<string> {
  if (!pushSupported())
    return "Web Push is not available here. On iPhone, add the app to the Home Screen first (Share > Add to Home Screen), then open it from there.";
  if ((await Notification.requestPermission()) !== "granted") return "Notifications were not allowed.";
  const { key } = await get<{ key: string }>("/push/vapid-public-key");
  const reg = (await registerWorker()) as ServiceWorkerRegistration;
  await navigator.serviceWorker.ready;
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64u.toBuf(key) }));
  await post("/push/subscribe", sub.toJSON());
  return "Alerts enabled on this device.";
}

export async function disablePush(): Promise<string> {
  const sub = await currentSubscription();
  if (!sub) return "This device was not subscribed.";
  await del("/push/subscribe", { endpoint: sub.endpoint });
  await sub.unsubscribe();
  return "Alerts turned off on this device.";
}

export type PnlMode = "off" | "sign" | "amounts";

export interface PnlState {
  mode: PnlMode | null;
  sent_at?: string | null;
  error?: string | null;
  open?: boolean;
}

/** This device's lock-screen P&L choice and the last one sent (null: alerts are not on here). */
export async function getPnl(): Promise<PnlState | null> {
  const sub = await currentSubscription();
  if (!sub) return null;
  const ask = () => get<PnlState>(`/push/pnl-ticker?endpoint=${encodeURIComponent(sub.endpoint)}`);
  const s = await ask();
  if (s.mode) return s;
  // on here, but the server no longer knows this device: tell it again
  await post("/push/subscribe", sub.toJSON());
  return ask();
}

/** What the owner reads under the choice: is it working, and if not, why. */
export function pnlLine(s: PnlState, at: (iso: string) => string): string {
  if (s.mode === "off") return "Off. Web Push alone does not show your P&L: choose what to show here.";
  if (s.error) return `The last one could not be sent (${s.error}).`;
  if (!s.sent_at) return "Sending the first one: it should show within half a minute.";
  return `Last sent ${at(s.sent_at)}. ${s.open ? "Updates every minute." : "No open position now, so it stays quiet."}`;
}

export async function setPnlMode(mode: PnlMode): Promise<void> {
  const sub = await currentSubscription();
  if (!sub) throw new Error("Turn on alerts on this device first.");
  await put("/push/pnl-ticker", { endpoint: sub.endpoint, mode });
}

/** A phone with the live P&L app (android/, api/routes/phones.py). */
export interface Phone {
  id: string;
  name: string;
  created_at: string;
  last_seen_at: string | null;
}

/** "SM-S921B" / "CPH2581" from the browser's name of the phone, else "Android phone". */
export function phoneName(ua: string): string {
  const model = /Android [^;)]*; ([^;)]+)/.exec(ua)?.[1]?.replace(/ Build.*/, "").trim();
  return model && model.length > 1 ? model.slice(0, 40) : "Android phone";
}

/** Opens the app with its key. The package is named, so no other app can catch the link. */
export function pairLink(url: string, token: string): string {
  const q = `u=${encodeURIComponent(url)}&t=${encodeURIComponent(token)}`;
  return `intent://pair?${q}#Intent;scheme=tradearena-live;package=in.co.tradearena.live;end`;
}
