// The service worker: what opens the app without internet. It keeps the files the app is made of,
// all of one version, and nothing else: it does not touch any other request, so no answer of /api/
// ever comes from here. What the device keeps of the casa is in src/kept.ts.
//
// A mistake in here can leave phones on an old app. How versions replace each other, and what to do
// when this file is the one that is broken, is in docs/DESIGN.md, "The app on a device".
//
// Notifications (#15) go at the end: listeners for "push" and "notificationclick".
declare const self: ServiceWorkerGlobalScope;
export {};

// Written by build.mjs, except what is between the % signs of "served", which the program writes
// (web/app.py): the headers of the page are kept with it, so other headers are another version.
declare const VERSION: string;
declare const FILES: string[]; // besides the page, "/"

const OURS = "nheww-app-";
const CACHE = OURS + VERSION;

/** All of the version or nothing: when this fails, the version that was there stays, whole, and
 * the browser tries again the next time it looks. */
async function install() {
  const isNew = !(await caches.has(CACHE));
  try {
    const cache = await caches.open(CACHE);
    const page = await fetch("/", { cache: "reload" });
    const text = await page.clone().text();
    // Between this file and the page yet another version may have been put on the server.
    if (!page.ok || !FILES.every((file) => text.includes(file))) {
      throw new Error("The page is of another version");
    }
    await cache.addAll(FILES);
    await cache.put("/", page);
  } catch (problem) {
    if (isNew) await caches.delete(CACHE);
    throw problem;
  }
  // No waiting for the old app to be closed, nor for its permission: it has everything it needs
  // loaded, and may be what is broken. An open page goes on as it is (src/update.ts).
  await self.skipWaiting();
}

/** The version before this one stays: a page of it may still be loading its files. */
async function activate() {
  const others = (await caches.keys()).filter((name) => name.startsWith(OURS) && name !== CACHE);
  await Promise.all(others.slice(0, -1).map((name) => caches.delete(name)));
  await self.clients.claim();
}

async function kept(request: Request, path: string): Promise<Response> {
  const found =
    (await (await caches.open(CACHE)).match(path)) ??
    (path === "/" ? undefined : await caches.match(path));
  return found ?? fetch(request); // the browser may have thrown the files away
}

self.addEventListener("install", (event) => event.waitUntil(install()));
self.addEventListener("activate", (event) => event.waitUntil(activate()));
self.addEventListener("fetch", (event) => {
  const { origin, pathname } = new URL(event.request.url);
  if (event.request.method !== "GET" || origin !== self.location.origin) return;
  if (pathname === "/" || pathname.startsWith("/assets/")) {
    event.respondWith(kept(event.request, pathname));
  }
});
