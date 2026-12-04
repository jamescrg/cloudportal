// The service worker of the installed app, served from /service-worker.js
// (apps/home/webapp.py) so the whole site is in its scope.
//
// It keeps two things and no more: the site's static files, so a page
// draws at once from the device, and the offline page, shown in place of
// a page that could not be fetched. It never keeps a page of the site
// itself, which is somebody's own, and never answers anything but a GET.

const CACHE = "static-v1";
const OFFLINE = "/offline/";

// What the offline page is made of, kept from the start
const OFFLINE_PARTS = [
  OFFLINE,
  "/static/css/base-colors.css",
  "/static/css/base-app.css",
  "/static/css/base-errors.css",
  "/static/images/cloudy-matcha.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(OFFLINE_PARTS))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

// A static file. One asked for by its version (?v=, the file's own date:
// cache_buster.py) never changes under that address, so the kept copy is
// served without asking; a newer version replaces the old one. One asked
// for plainly is fetched, and the kept copy is for when it cannot be.
async function staticFile(request) {
  const cache = await caches.open(CACHE);
  const url = new URL(request.url);
  const versioned = url.searchParams.has("v");
  if (versioned) {
    const kept = await cache.match(request);
    if (kept) return kept;
  }
  try {
    const response = await fetch(request);
    if (response.ok) {
      if (versioned) {
        const others = await cache.keys();
        await Promise.all(
          others.filter((other) => new URL(other.url).pathname === url.pathname).map((other) => cache.delete(other)),
        );
      }
      await cache.put(request, response.clone());
    }
    return response;
  } catch (error) {
    const kept = await cache.match(request, { ignoreSearch: true });
    if (kept) return kept;
    throw error;
  }
}

// A page: always from the network, and the offline page if that fails
async function page(request) {
  try {
    return await fetch(request);
  } catch (error) {
    const cache = await caches.open(CACHE);
    return (await cache.match(OFFLINE)) || Response.error();
  }
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(staticFile(request));
  } else if (request.mode === "navigate") {
    event.respondWith(page(request));
  }
});
