/* ORION service worker. Live server data is never cached; this only shows a friendly page when the server is out of reach. */
"use strict";
const CACHE = "orion-offline-v1", OFFLINE = "/static/offline.html";
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then(c => c.add(OFFLINE))); });
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  // Page loads only. Everything under /api, downloads included, goes straight to the network.
  if (e.request.mode !== "navigate" || new URL(e.request.url).pathname.startsWith("/api/")) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
