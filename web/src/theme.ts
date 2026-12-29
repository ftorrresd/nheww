// Light, dim or dark: the device's own setting, light or dark, until the person chooses one on this device. The choice is of the
// device and not of a login, so it is there at the login page too, and is in localStorage, the one place
// that can be read before anything is drawn (early.ts). The page says which it is in `data-theme`, and
// styles/tokens.css has the colours of each once.
//
// It is in the early script too, so it asks for nothing: the parts that are seen are in theme-button.tsx.

export type Theme = "light" | "dim" | "dark";
export const THEMES: readonly Theme[] = ["light", "dim", "dark"];

const KEPT = "nheww-theme";
const dark = matchMedia("(prefers-color-scheme: dark)");
const watchers = new Set<() => void>();
let choice = kept();

function kept(): Theme | null {
  try {
    const found = localStorage.getItem(KEPT);
    return THEMES.find((one) => one === found) ?? null;
  } catch {
    return null; // this browser keeps nothing: the choice lasts as long as the page
  }
}

/** What the person chose here; null: whatever the device is set to. */
export const chosen = () => choice;

/** The one in use. */
export const theme = (): Theme => choice ?? (dark.matches ? "dark" : "light");

export function choose(one: Theme | null) {
  choice = one;
  try {
    if (one) localStorage.setItem(KEPT, one);
    else localStorage.removeItem(KEPT);
  } catch {
    // As above.
  }
  apply();
}

/** Put the page in it: all at once, with nothing that fades from one to the other. */
export function apply() {
  const now = theme();
  const root = document.documentElement;
  if (root.dataset.theme !== now) {
    root.dataset.changing = "";
    root.dataset.theme = now;
    for (const bar of document.querySelectorAll<HTMLMetaElement>("meta[name=theme-color]")) {
      bar.media = bar.dataset.of === now ? "all" : "not all";
    }
    // What the browser draws before it has the style sheet.
    document.querySelector<HTMLMetaElement>("meta[name=color-scheme]")!.content = now === "dark" ? "dark" : "light";
    if (document.body) void document.body.offsetHeight; // the new colours, before things may fade again
    delete root.dataset.changing;
  }
  for (const watcher of watchers) watcher();
}

/** Follow the device, and the other tabs. */
export function followTheme() {
  dark.addEventListener("change", apply);
  addEventListener("storage", ({ key }) => {
    if (key !== KEPT && key !== null) return;
    choice = kept();
    apply();
  });
}

/** -> what ends it. */
export function watchTheme(watcher: () => void): () => void {
  watchers.add(watcher);
  return () => void watchers.delete(watcher);
}
