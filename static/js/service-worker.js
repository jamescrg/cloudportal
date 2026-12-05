// The site was for a while installable as an app, and this was its
// service worker. It no longer is; a browser that took the old worker
// still asks here for a newer one, and this is it: it throws away what
// the old one kept, takes itself off, and reloads the pages it held so
// they are served plainly again. It answers no request.
//
// Served from /service-worker.js (apps/home/webapp.py), where the old one
// was. Once no browser can still hold the old worker, this file, its view
// and its route can go.

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.map((name) => caches.delete(name))))
      .then(() => self.registration.unregister())
      .then(() => self.clients.matchAll({ type: "window" }))
      .then((pages) => Promise.all(pages.map((page) => page.navigate(page.url).catch(() => {})))),
  );
});
