import { useEffect, useState } from "preact/hooks";
import { REAIS } from "./amount";
import { Meter } from "./cotas";
import { Icon } from "./icons";
import { cameBack, type Panel, positive } from "./painel";
import { monthName, shortMonth } from "./periods";

/** Render again when the figures change. */
export function useFigures(panel: Panel) {
  const [, render] = useState(0);
  useEffect(() => {
    render((n) => n + 1); // they may have come before this was on the page
    return panel.watch(() => render((n) => n + 1));
  }, [panel]);
}

const LIMIT = { under: "", near: "perto do limite", over: "acima do limite" };

/** This month's cotas together or, in a casa without any, what was spent. Nothing until it is known. */
function MonthFigure({ panel }: { panel: Panel }) {
  const { this_month: month, cotas_now: cotas, month_gone } = panel.figures.seen ?? {};
  if (!month) return null;
  const name = monthName(month.month);
  if (!cotas) {
    return (
      <>
        <span class="about">
          {cameBack(month.spending) ? "Voltou em" : "Gastos em"} {name}
        </span>{" "}
        <b class="sum">
          {REAIS}
          {positive(month.spending)}
        </b>
      </>
    );
  }
  const how = cotas.left === "0,00" ? "no limite" : LIMIT[cotas.state];
  return (
    <>
      <span class={`about ${cotas.state}`}>
        <span class="whole-name">
          Cotas de {name}
          {how && ","}
        </span>
        <span class="short-name" aria-hidden="true">
          Cotas · {shortMonth(month.month)}
          {how && ","}
        </span>
        {how && (
          <>
            {" "}
            <span class="how">{how}</span>
          </>
        )}
      </span>{" "}
      <span class="sum">
        {cameBack(cotas.spent) && "voltou "}
        {REAIS}
        {positive(cotas.spent)}
        {!cameBack(cotas.spent) && (
          <>
            {" "}
            <span class="whole">
              de {REAIS}
              {cotas.limit.replace(/,00$/, "")}
            </span>
          </>
        )}
      </span>
      <Meter use={cotas} gone={month_gone} />
    </>
  );
}

/** At the top of the conversa, and the way to the Painel. */
export function MonthLine({ panel }: { panel: Panel }) {
  useFigures(panel);
  return (
    <nav class="this-month" aria-label="Este mês">
      <a href="#/painel">
        <Icon of="painel" size={18} />
        {panel.figures.seen?.this_month ? <MonthFigure panel={panel} /> : <span class="about">Painel</span>}
        <Icon of="right" size={16} />
      </a>
    </nav>
  );
}
