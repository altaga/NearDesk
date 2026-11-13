// NearDesk service worker: makes the desk installable and shows a clear offline page.
// It never caches anything from /v1 (sessions, chat, board data): those always go to the network.
const OFFLINE = new Response(
  "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>NearDesk offline</title>" +
    "<body style='background:#0B0D11;color:#EDEDEF;font:16px system-ui;display:grid;place-items:center;height:100vh;margin:0;text-align:center'>" +
    "<div><h1>You are offline</h1><p>NearDesk needs the network to reach your board. Reconnect and reload.</p></div>",
  { headers: { "content-type": "text/html; charset=utf-8" } }
);

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || req.mode !== "navigate") return; // only page loads; everything else untouched
  event.respondWith(fetch(req).catch(() => OFFLINE.clone()));
});
