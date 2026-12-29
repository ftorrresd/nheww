// What the coming months have committed and free, and what this one still expects until its end. The program
// works it all out (ahead.py); here it is put into words.
//
// What is expected is pale with an edge, and its words say so. An amount that nobody knows yet has "cerca de"
// in the name of its figure, so that the largest ones still fit on their line.
import type { Amount, MonthShown, Painel, PeriodShown, Previsto } from "./api-types";
import { PrevistoLine } from "./fixos";
import { cameBack, positive } from "./painel";
import { fullMonth } from "./periods";

/** What the three figures of a period that has not begun are called. */
export const COMING_WORDS = {
  income: "Deve entrar",
  spending: "Já comprometido",
  back: "Deve voltar",
  left: "Fica livre",
  short: "Vai faltar",
};

const about = (name: string, estimate: boolean) => (estimate ? `${name}, cerca de` : name);

interface FigureProps {
  of: string;
  name: string;
  amount: string;
  period: PeriodShown;
  largest?: boolean;
}

function Figure({ of, name, amount, period, largest = false }: FigureProps) {
  return (
    <li class={largest ? "spending" : ""}>
      <a href={`#/painel/${period.text}/${of}`} data-of={of}>
        <span>{name}</span>{" "}
        <b class={largest ? "largest" : ""} style={{ "--letters": positive(amount).length }}>
          <span class="hidden">R$ </span>
          {positive(amount)}
        </b>
      </a>
    </li>
  );
}

/** A period that has not begun: what is free first, for that is what one plans with. When nothing is
 * expected in, there is nothing to be free of, and what is committed comes first. */
export function Plan({ seen }: { seen: Painel }) {
  const { period, income, spending, left, estimates } = seen;
  const words = COMING_WORDS;
  const free = {
    of: "left",
    name: about(left.startsWith("-") ? words.short : words.left, estimates.includes("left")),
    amount: left,
  };
  const committed = {
    of: "spending",
    name: about(cameBack(spending) ? words.back : words.spending, estimates.includes("spending")),
    amount: spending,
  };
  const comes = { of: "income", name: about(words.income, estimates.includes("income")), amount: income };
  const figures = income === "0,00" ? [committed, comes, free] : [free, comes, committed];
  return (
    <ul class="card summary is-entry is-pale">
      {figures.map((figure, n) => (
        <Figure key={figure.of} {...figure} period={period} largest={n === 0} />
      ))}
    </ul>
  );
}

/** The same, for who hears it when the month changes. */
export function inOneSentence({ income, spending, left }: Painel): string {
  const [out, end] = [cameBack(spending) ? "deve voltar" : "já comprometido", left.startsWith("-") ? "vai faltar" : "fica livre"];
  return `${out} R$ ${positive(spending)}, deve entrar R$ ${income}, ${end} R$ ${positive(left)}`;
}

const ends = ({ amount }: Amount) => (amount.startsWith("-") ? "Deve faltar" : "Deve sobrar");

/** Under what happened this month: what is still expected until its end. */
export function UntilTheEnd({ seen: { still, period } }: { seen: Painel }) {
  if (!still) return null;
  const { income, spending, left } = still;
  const figures = [
    { of: "still-left", name: ends(left), is: left },
    { of: "still-income", name: "Ainda deve entrar", is: income },
    { of: "still-spending", name: "Ainda deve sair", is: spending },
  ];
  return (
    <section>
      <h2>Até o fim do mês</h2>
      <ul class="card until-the-end is-entry is-pale">
        {figures.map(({ of, name, is }) => (
          <Figure key={of} of={of} name={about(name, is.estimate)} amount={is.amount} period={period} />
        ))}
      </ul>
    </section>
  );
}

/** What a list of one of these figures is called, and what is in it. */
export function aheadName(of: string, amount: string, state: PeriodShown["state"], back: string, saved: string) {
  const less = amount.startsWith("-");
  if (of === "still-income") return { name: "Ainda deve entrar", note: "Até o fim do mês" };
  if (of === "still-spending") return { name: "Ainda deve sair", note: "Até o fim do mês" };
  if (of === "still-left") {
    return {
      name: less ? "Deve faltar" : "Deve sobrar",
      note: `No fim do mês: o que já entrou${back} e ainda deve entrar (+), menos o que já saiu e ainda deve sair${saved}`,
    };
  }
  if (state !== "coming") return null;
  if (of === "spending" && !less) {
    return { name: COMING_WORDS.spending, note: "Os fixos, as parcelas e o que mais já está registrado" };
  }
  if (of === "left") {
    return {
      name: less ? COMING_WORDS.short : COMING_WORDS.left,
      note: "O que deve entrar (+) menos o que já está comprometido",
    };
  }
  return null;
}

/** The previstos that are in a figure, before its lançamentos. */
export function Foreseen({ previstos, today }: { previstos: Previsto[]; today: string }) {
  if (!previstos.length) return null;
  return (
    <section>
      <h2>Previstos</h2>
      <ul class="entries expected-ones" aria-label="Previstos">
        {previstos.map((one) => (
          <li key={`${one.fixo} ${one.month}`} class="message entry expects">
            <PrevistoLine {...{ one, today }} folded />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** What a column says of its month, beside the amount of what happened: "R$ 300,00 gastos até agora". */
export const stillToGo = ({ still }: MonthShown) => (still ? `, e ainda devem sair R$ ${still}` : "");

/** The month that is pointed at, beside the title of the columns. */
export function pointedAt(shown: MonthShown, back: string): string {
  const { month, spending, still, estimate } = shown;
  const more = still ? ` + ${still} previstos` : "";
  const said = `${cameBack(spending) ? `${back} ` : ""}${positive(spending)}${more}`;
  return `${fullMonth(month)}: ${estimate ? "cerca de " : ""}${said}`;
}
