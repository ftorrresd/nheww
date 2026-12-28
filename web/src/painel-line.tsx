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

/** The line at the top of the conversa: this month in short, and the way to the Painel. */
export function MonthLine({ panel }: { panel: Panel }) {
  useFigures(panel);
  const month = panel.figures.seen?.this_month;
  return (
    <nav aria-label="Painel">
      <a class="month-line" href="#/painel">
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
          <path d="M6.5 3.5L12 9l-5.5 5.5" />
        </svg>
      </a>
    </nav>
  );
}
