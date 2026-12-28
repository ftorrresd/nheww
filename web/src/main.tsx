import { render } from "preact";
import { App } from "./app";
import { Dev } from "./dev";
import "./style.css";
import { keepUpToDate } from "./update";


render(
  <Dev>
    <App />
  </Dev>,
  document.getElementById("app")!,
);

keepUpToDate();
