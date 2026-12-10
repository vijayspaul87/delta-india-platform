// Web Push on this device. The service worker lives at /app/sw.js (scope /app/).
import { del, get, post } from "./api";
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
