// The service worker: what opens the app without internet. It keeps the files the app is made of,
// all of one version, and nothing else: it does not touch any other request, so no answer of /api/
// ever comes from here. What the device keeps of the casa is in src/kept.ts.
//
// A mistake in here can leave phones on an old app. How versions replace each other, and what to do
// when this file is the one that is broken, is in docs/DESIGN.md, "The app on a device".
//
// It also shows the notifications, at the end. What they say comes from src/nheww/notifications.py.
//
// And it takes what other apps share with nheww, which no page can.
import { keepShared } from "../src/kept";

declare const self: ServiceWorkerGlobalScope;

// Written by build.mjs, except what is between the % signs of "served", which the program writes
// (web/app.py): the headers of the page are kept with it, so other headers are another version.
declare const VERSION: string;
declare const FILES: string[]; // besides the page, "/"
declare const ICON: string;
declare const BADGE: string; // the mark alone, which Android puts in its bar at the top

// Dev mode asks for it as "/sw.js?dev", for the notifications alone (src/notifications.tsx).
const KEEPS = self.location.search !== "?dev";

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

self.addEventListener("install", (event) => event.waitUntil(KEEPS ? install() : self.skipWaiting()));
self.addEventListener("activate", (event) => event.waitUntil(KEEPS ? activate() : self.clients.claim()));
self.addEventListener("fetch", (event) => {
  if (!KEEPS) return;
  const { origin, pathname } = new URL(event.request.url);
  if (event.request.method === "POST" && origin === self.location.origin && pathname === SHARE) {
    // Only a page of its own: inside another site's page the app does not open.
    if (event.request.destination === "document") event.respondWith(shared(event.request));
    return;
  }
  if (event.request.method !== "GET" || origin !== self.location.origin) return;
  if (pathname === "/" || pathname.startsWith("/assets/")) {
    event.respondWith(kept(event.request, pathname));
  }
});

// --- sharing from another app -----------------------------------------------------------------------

const SHARE = "/compartilhar"; // as in manifest.json

/** What Android's Share menu sends: a form. It stays on the device, and the app shows it, waiting
 * for the person to send it. Any site can make a browser send the same form, and nothing here tells
 * the two apart, so nothing more than that may ever happen with it.
 *
 * When it cannot be kept the app finds nothing, and says so. */
async function shared(request: Request): Promise<Response> {
  try {
    const form = await request.formData();
    const texts = (name: string) =>
      form.getAll(name).filter((value) => typeof value === "string" && value.trim() !== "") as string[];
    const files = form.getAll("files").filter((value) => value instanceof File && (value.size > 0 || value.name));
    const text = [...texts("text"), ...texts("url")].join("\n") || (files.length ? "" : texts("title").join("\n"));
    if (text || files.length) await keepShared(text.replaceAll("\r\n", "\n").trim(), files as File[]);
  } catch {
    // Cut in the middle, or there is no room.
  }
  return Response.redirect("/#/compartilhado", 303); // SHARED in src/place.ts
}

// --- notifications ----------------------------------------------------------------------------------

interface Notice {
  title: string;
  body: string;
  place: number | null; // in the conversa
  tag: string | null; // one takes the place of another with the same
  address?: string | null; // what a tap opens when it is no item of the conversa: "#/painel"
  quiet: boolean; // it only takes the words of that one away
}

function received(event: PushEvent): Notice {
  try {
    return event.data!.json() as Notice;
  } catch {
    return { title: "nheww", body: "Tem novidade na conversa.", place: null, tag: null, quiet: false };
  }
}

/** Always one, whatever arrived: an iPhone takes the permission away from an app that is sent
 * something and shows nothing, and Chrome shows words of its own. */
async function show({ title, body, place, address, tag, quiet }: Notice) {
  const more = tag ? { tag, renotify: !quiet, silent: quiet } : {}; // it sounds again: it is news
  await self.registration.showNotification(title, {
    body,
    icon: ICON,
    badge: BADGE,
    lang: "pt-BR",
    data: address ?? place,
    ...more,
  });
}

/** Open the conversa at what the notification is about: in the app if it is open, which knows how
 * to get there without losing anything (src/app.tsx). */
async function open(place: unknown) {
  let address = typeof place === "number" ? `#/mensagem/${place}` : "#";
  if (typeof place === "string" && place.startsWith("#/")) address = place;
  const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const page = pages.find((one) => one.visibilityState === "visible") ?? pages[0];
  if (!page) {
    await self.clients.openWindow(`/${address}`);
    return;
  }
  page.postMessage({ open: address });
  await page.focus().catch(() => {});
}

self.addEventListener("push", (event) => event.waitUntil(show(received(event))));
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(open(event.notification.data));
});
