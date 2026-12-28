// The service worker (worker/sw.ts), and changing an open app for a new version.
//
// The browser fetches a new version by itself when the app opens, and here it is asked to look at
// other moments. Once a new one has all its files it is what the next opening shows, whatever this
// page does. What is left for this page is to give way at a moment when nobody notices.
import { dev } from "./dev";
import { written } from "./kept";

let old = false; // a newer version took over from the one this page is of
let used = false; // someone touched this page, or pressed a key

/** Is there something here that would be lost, or a person in the middle of it? A page that records
 * audio (#13), or waits for a picture being chosen (#12), has to say so here. */
function writing(): boolean {
  const fields = document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
    "textarea, input:not([type=checkbox], .dates input)", // those say which period is shown
  );
  return [...fields].some((field) => field.value !== "");
}

const canChange = () => old && !writing() && (document.hidden || !used);

async function change() {
  if (!canChange()) return;
  await written();
  if (canChange()) location.reload();
}

/** See whether there is a new version. */
export async function lookForNewVersion() {
  if (dev) return;
  try {
    await (await navigator.serviceWorker?.getRegistration())?.update();
  } catch {
    // No connection, or a version that cannot be installed: this one stays.
  }
}

/** In dev mode there is no service worker: a reload shows what was just built. */
export function keepUpToDate() {
  const workers = navigator.serviceWorker;
  if (dev || !workers) return;
  let first = !workers.controller; // the first one of this device replaces nothing
  workers.addEventListener("controllerchange", () => {
    old = !first;
    first = false;
    void change();
  });
  for (const kind of ["pointerdown", "keydown"]) {
    addEventListener(kind, () => (used = true), { capture: true, once: true });
  }
  document.addEventListener("visibilitychange", () => {
    void change();
    if (!document.hidden) void lookForNewVersion();
  });
  workers.register("/sw.js").catch(() => {}); // the app works without it
}
