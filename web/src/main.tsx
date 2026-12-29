import { render } from "preact";
import { App } from "./app";
import { Dev } from "./dev";
import "./styles/all.css";
import { followTheme } from "./theme";
import { keepUpToDate } from "./update";

render(
  <Dev>
    <App />
  </Dev>,
  document.getElementById("app")!,
);

followTheme();
keepUpToDate();
