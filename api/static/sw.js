"use strict";
// Service worker: shows Web Push alerts from the Alert agent.
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { title: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(d.title || "Alert", {
    body: d.body || "", tag: d.kind, renotify: true,
    requireInteraction: d.severity === "critical",
  }));
});
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(self.clients.openWindow("/ui"));
});
