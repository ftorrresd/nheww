// Runs before anything is drawn: index.html asks for it before the style sheet, and the browser waits for
// it. A file of its own, because nothing inline may run, and the app itself comes after the page.
import { apply } from "./theme";

apply();

// Who is logged in, which everything waits for: asked here, it is known when the app arrives. On a slow
// phone that is half a second of each opening (src/api.ts takes it).
globalThis.whoIsHere = fetch("/api/me");
globalThis.whoIsHere.catch(() => {}); // without internet; whoever takes it hears of that
