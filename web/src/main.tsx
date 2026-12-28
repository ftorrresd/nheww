import { render } from "preact";
import { App } from "./app";
import { Dev } from "./dev";
import "./style.css";

render(
  <Dev>
    <App />
  </Dev>,
  document.getElementById("app")!,
);
