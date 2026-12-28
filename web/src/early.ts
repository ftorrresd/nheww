// Runs before anything is drawn: index.html asks for it before the style sheet, and the browser waits for
// it. A file of its own, because nothing inline may run, and the app itself comes after the page.
import { apply } from "./theme";

apply();
