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

/** This month's cotas together or, in a casa without any, what was spent: in the rail beside the name of the
 * Painel, and in the line at the top of the conversa. Nothing until it is known. */
export function MonthFigure({ panel }: { panel: Panel }) {
  const { this_month: month, cotas_now: cotas, month_gone } = panel.figures.seen ?? {};
  if (!month) return null;
  const name = monthName(month.month);
  if (!cotas) {
    return (
      <>
        <span class="about">
          {cameBack(month.spending) ? "De volta em" : "Gastos em"} {name}
        </span>{" "}
        <b class="sum">
          <span class="hidden">R$ </span>
          {positive(month.spending)}
        </b>
      </>
    );
  }
  const how = cotas.left === "0,00" ? "no limite" : LIMIT[cotas.state];
  return (
    <>
      <span class={`about ${cotas.state}`}>
        Cotas de {name}
        {how && (
          <>
            , <span class="how">{how}</span>
          </>
        )}
      </span>{" "}
      <span class="sum">
        {cameBack(cotas.spent) && "voltou "}
        <span class="hidden">R$ </span>
        {positive(cotas.spent)}
        {!cameBack(cotas.spent) && (
          <>
            {" "}
            <span class="whole">
              de <span class="hidden">R$ </span>
              {cotas.limit.replace(/,00$/, "")}
            </span>
          </>
        )}
      </span>
      <Meter use={cotas} gone={month_gone} />
    </>
  );
}

/** At the top of the conversa, where there is no rail: the same, and the way to the Painel. */
export function MonthLine({ panel }: { panel: Panel }) {
  useFigures(panel);
  return (
    <nav class="this-month" aria-label="Este mês">
      <a href="#/painel">
        <span class="shape square" aria-hidden="true" />
        {panel.figures.seen?.this_month ? <MonthFigure panel={panel} /> : <span class="about">Painel</span>}
        <svg aria-hidden="true" viewBox="0 0 18 18" width="16" height="16">
          <path d="M6.5 3.5L12 9l-5.5 5.5" />
        </svg>
      </a>
    </nav>
  );
}
