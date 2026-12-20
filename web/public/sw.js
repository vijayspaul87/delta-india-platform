"use strict";
// Service worker for the installed app (scope /app/). It only shows Web Push alerts from the
// Alert agent. It caches nothing: trading data must always be fresh and is never stored here.
//
// Lock-screen text is a summary only (PLAN.md section 7): the alert title and its severity.
// Details (sizes, prices, IPs) stay in the app under Settings > Alerts. The one exception is
// the P&L line (type "pnl"), which the owner turns on per phone in Settings > Alerts; it shows
// amounts only if they chose "with amounts", and replaces itself quietly (tag "pnl").
const LABEL = { critical: "Critical alert", important: "Important alert", info: "Alert" };

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let d;
  try {
    d = event.data ? event.data.json() : {};
  } catch {
    d = {};
  }
  if (d.type === "pnl") {
    event.waitUntil(
      self.registration.showNotification(String(d.title || "TradeArena").slice(0, 80), {
        body: String(d.body || "").slice(0, 200),
        tag: "pnl",
        renotify: false,
        silent: true,
        icon: "/app/icon-192.png",
        badge: "/app/icon-192.png",
        data: { url: "/app/positions" },
      }),
    );
    return;
  }
  const severity = typeof d.severity === "string" ? d.severity : "info";
  const title = String(d.title || "TradeArena alert").slice(0, 80);
  event.waitUntil(
    self.registration.showNotification(title, {
      body: `${LABEL[severity] || "Alert"}: open the app for details`,
      tag: typeof d.kind === "string" ? d.kind : "alert",
      renotify: true,
      requireInteraction: severity === "critical",
      icon: "/app/icon-192.png",
      badge: "/app/icon-192.png",
      data: { url: "/app/settings/alerts" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/app/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      for (const w of wins) {
        if (w.url.includes("/app/") && "focus" in w) {
          w.navigate(url).catch(() => {});
          return w.focus();
        }
      }
      return self.clients.openWindow(url);
    }),
  );
});
