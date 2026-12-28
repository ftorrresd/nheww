import { useEffect, useState } from "preact/hooks";
import { cameBack, type Panel, positive } from "./painel";
import { monthName } from "./periods";

/** Render again when the figures change. */
export function useFigures(panel: Panel) {
  const [, render] = useState(0);
  useEffect(() => {
    render((n) => n + 1); // they may have come before this was on the page
    return panel.watch(() => render((n) => n + 1));
  }, [panel]);
}

/** The Painel beside the conversa, on a wide screen: is it there, and what puts it there or away. */
export interface Beside {
  shown: boolean;
  toggle: () => void;
}

/** The line at the top of the conversa: this month in short, and the way to the Painel. Where there is
 * room for both (`beside`) it opens and closes it. */
export function MonthLine({ panel, beside }: { panel: Panel; beside?: Beside }) {
  useFigures(panel);
  const month = panel.figures.seen?.this_month;
  // It is on the right: open, the arrow sends it back there, and closed, brings it from there.
  const brings = beside && !beside.shown;
  const line = (
    <>
      {month ? (
        <>
          <span>
            {cameBack(month.spending) ? "De volta em" : "Gastos em"} {monthName(month.month)}
          </span>{" "}
          <b>
            <span class="hidden">R$ </span>
            {positive(month.spending)}
          </b>
        </>
      ) : (
        <span>Painel</span>
      )}
      <svg aria-hidden="true" viewBox="0 0 18 18" width="18" height="18">
        <path d={brings ? "M11.5 3.5L6 9l5.5 5.5" : "M6.5 3.5L12 9l-5.5 5.5"} />
      </svg>
    </>
  );
  return (
    <nav aria-label="Painel">
      {beside ? (
        <button
          type="button"
          class="month-line"
          aria-expanded={beside.shown}
          title={beside.shown ? "Fechar o Painel" : "Abrir o Painel"}
          onClick={beside.toggle}
        >
          {line}
        </button>
      ) : (
        <a class="month-line" href="#/painel">
          {line}
        </a>
      )}
    </nav>
  );
}
