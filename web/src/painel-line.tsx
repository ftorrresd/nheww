import { useEffect, useState } from "preact/hooks";
import { Meter } from "./cotas";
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

const LIMIT = { under: "", near: "perto do limite", over: "acima do limite" };

/** The line at the top of the conversa: this month's cotas together or, in a casa without any, what
 * was spent. It is the way to the Painel. */
export function MonthLine({ panel }: { panel: Panel }) {
  useFigures(panel);
  const { this_month: month, cotas_now: cotas, month_gone } = panel.figures.seen ?? {};
  const how = cotas && (cotas.left === "0,00" ? "no limite" : LIMIT[cotas.state]);
  return (
    <nav aria-label="Painel">
      <a class={`month-line ${cotas ? `cotas ${cotas.state}` : ""}`} href="#/painel">
        {month && cotas ? (
          <>
            <span>
              Cotas de {monthName(month.month)}
              {how && (
                <>
                  , <span class="how">{how}</span>
                </>
              )}
            </span>{" "}
            <span>
              <b>
                {cameBack(cotas.spent) && "voltou "}
                <span class="hidden">R$ </span>
                {positive(cotas.spent)}
              </b>
              {!cameBack(cotas.spent) && (
                <>
                  {" "}
                  de <span class="hidden">R$ </span>
                  {cotas.limit.replace(/,00$/, "")}
                </>
              )}
            </span>
            <Meter use={cotas} gone={month_gone} />
          </>
        ) : month ? (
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
