// The way out when the service worker itself is what is broken: one that does nothing but remove
// the files the others kept. With it in the place of sw.ts (WORKER in build.mjs) the app comes from
// the server at every opening, and does not open without internet. It has to be served: phones keep
// the old one for as long as /sw.js is only missing.
declare const self: ServiceWorkerGlobalScope;
export {};

async function clear() {
  const names = (await caches.keys()).filter((name) => name.startsWith("nheww-app-"));
  await Promise.all(names.map((name) => caches.delete(name)));
  await self.clients.claim();
}

self.addEventListener("install", () => void self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(clear()));
