import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Behind, Entry, MonthShown, Painel, PeriodShown, Share } from "./api-types";
import { aheadName, COMING_WORDS, Foreseen, inOneSentence, Plan, pointedAt, stillToGo, UntilTheEnd } from "./ahead";
import { CartaoList, FaturaPage, inFatura } from "./cartoes";
import { CategoryList } from "./categories";
import { dayAndHour, really } from "./clock";
import { CotaList } from "./cotas";
import type { Editable } from "./entry";
import { Expected, FixoList } from "./fixos";
import { Line } from "./messages";
import { inMeta, MetaList, MetaPage, type Moving, SavingLines } from "./metas";
import { CATEGORIES, cameBack, FIXOS, type Panel, positive } from "./painel";
import { useFigures } from "./painel-line";
import { dayName, fullMonth, periodName, shortMonth } from "./periods";
import { backTo, parts, swap } from "./place";
import { ALL, FullList, placeOf } from "./search";

interface PainelPageProps {
  panel: Panel;
  wide: boolean;
  quiet?: boolean; // it opens again where it was, and leaves the focus where that is
  onClose?: () => void; // on a wide screen
  onEdit: (what: Editable) => void; // of a lançamento
  onCota: (which: number | "new") => void;
  onCartao: (which: number | "new") => void;
  onMeta: (which: number | "new") => void;
  onSaving: (what: Moving) => void; // money of a meta
  onAdd: () => void; // one more
}

/** The Painel, the lançamentos behind one of its figures, or the list of categorias
 * or of fixos: the page of one address. On a computer
 * (`wide`) it is beside the conversa, which keeps the focus and the title of the page. */
export function PainelPage(props: PainelPageProps) {
  const { panel, wide, quiet = false, onClose, onEdit, onSaving, onAdd } = props;
  useFigures(panel);
  const { of: here } = panel;
  const page = useRef<HTMLDivElement>(null);
  const listing = here !== "";
  const { seen } = panel.figures;
  const { chat } = panel;

  // Back where the person was, once there is something to scroll.
  const { of: kept } = parts(here);
  const managed = kept === CATEGORIES ? panel.categories : kept === FIXOS ? panel.fixos : null;
  const there = managed
    ? managed.seen !== null
    : listing
      ? panel.listed !== null
      : seen !== null;
  useLayoutEffect(() => {
    if (there) page.current!.scrollTop = panel.scrolls.get(here) ?? 0;
  }, [there]);
  useEffect(() => {
    if (!wide) document.title = "Painel · nheww";
    const of = !listing && panel.opened;
    if (of) panel.opened = null;
    if (quiet) return;
    const figure = of && page.current!.querySelector<HTMLElement>(`[data-of="${of}"]`);
    if (figure) figure.focus({ preventScroll: true });
    else if (!wide || listing) page.current!.querySelector("h1")?.focus({ preventScroll: true });
  }, []);

  // What had the focus may go with a change, such as a lançamento that is now of another category.
  const inside = page.current?.contains(document.activeElement);
  useLayoutEffect(() => {
    if (inside && !page.current!.contains(document.activeElement)) {
      page.current!.querySelector("h1")?.focus({ preventScroll: true });
    }
  });

  const all = parts(here).of === ALL;
  const back = all || inFatura(here) || inMeta(here) ? "#/painel" : listing ? `#/painel/${parts(here).period}` : "#";
  return (
    <div
      class="painel"
      ref={page}
      role={wide ? "region" : "main"} // the same element, so that turning a tablet loses nothing
      aria-label={wide ? "Painel" : undefined}
      tabIndex={-1}
      onScroll={() => {
        // One can still come when the page is gone: it says nothing of where the person was.
        if (page.current) panel.scrolls.set(here, page.current.scrollTop);
      }}
    >
      {onClose && (
        <button type="button" class="close icon" aria-label="Fechar o Painel" title="Fechar o Painel" onClick={onClose}>
          <svg aria-hidden="true" viewBox="0 0 20 20" width="18" height="18">
            <path d="M4 4l12 12M16 4L4 16" />
          </svg>
        </button>
      )}
      {(listing || !wide) && (
        <a class="back" href={back} onClick={(event) => backTo(event, back)}>
          <svg aria-hidden="true" viewBox="0 0 18 18" width="18" height="18">
            <path d="M11.5 3.5L6 9l5.5 5.5" />
          </svg>
          {listing ? "Painel" : "Conversa"}
        </a>
      )}
      {managed ? (
        <>
          {kept === FIXOS ? <FixoList panel={panel} /> : <CategoryList panel={panel} />}
          <Problem of={managed} />
        </>
      ) : all ? (
        <FullList {...{ panel, onEdit, onAdd }} />
      ) : inFatura(here) ? (
        <FaturaPage panel={panel} onEdit={onEdit} />
      ) : inMeta(here) ? (
        <MetaPage {...{ panel, onSaving }} />
      ) : listing ? (
        <List {...{ panel, onEdit, onSaving }} />
      ) : (
        <Figures {...props} />
      )}
      {!chat.connected && chat.offline && there && !managed && (
        <p class="note offline">Sem conexão. Valores de {dayAndHour(really(panel.at))}.</p>
      )}
    </div>
  );
}

export function Problem({ of }: { of: Panel["figures" | "list" | "categories" | "fixos"] }) {
  if (!of.problem) return null;
  return (
    <div class="trouble">
      <p class="error" role="alert">
        {of.problem.message}
      </p>
      <button type="button" class="quiet" onClick={of.retry}>
        Tentar de novo
      </button>
    </div>
  );
}

// --- the figures -----------------------------------------------------------------------------------

function Figures({ panel, onCota, onCartao, onMeta, onSaving, onAdd }: PainelPageProps) {
  const { figures, chat } = panel;
  const { seen } = figures;
  if (!seen) {
    return (
      <>
        <h1 tabIndex={-1}>Painel</h1>
        {figures.problem ? <Problem of={figures} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { period, today } = seen;
  const name = periodName(period, today);
  const other = figures.answers !== figures.wanted; // the one asked for is on its way
  return (
    <>
      <div class="head">
        <h1 tabIndex={-1} class={period.kind}>
          {name}
        </h1>
        <Around period={period} />
      </div>
      {/* Said when it changes, also by the other person. */}
      <p class="hidden" aria-live="polite">
        {name}: {period.state === "coming" ? inOneSentence(seen) : `${cameBack(seen.spending) ? "voltou" : "saiu"} R$ ${positive(seen.spending)}, entrou R$ ${seen.income}`}
      </p>
      {(chat.connected || other) && <Problem of={figures} />}
      <Choice period={period} />
      <div class={other ? "waiting" : ""} aria-busy={other && !figures.problem}>
        {period.state === "coming" && holds(seen) ? (
          <Plan seen={seen} />
        ) : seen.entries || seen.coming || seen.saved ? (
          <Summary seen={seen} />
        ) : (
          <Empty period={period} />
        )}
        <UntilTheEnd seen={seen} />
        <div class="ledger">
          <Add panel={panel} onAdd={onAdd} />
          <a class="quiet" href={placeOf({})} data-of={ALL} aria-label="Buscar lançamentos">
            Buscar
          </a>
        </div>
        <CotaList panel={panel} seen={seen} onEdit={onCota} />
        <section>
          <div class="head">
            <h2>Fixos</h2>
            <a class="link" href={listOf(period, FIXOS)} data-of={FIXOS}>
              Editar fixos
            </a>
          </div>
          <Expected previstos={seen.previstos ?? []} today={today} />
        </section>
        <CartaoList panel={panel} seen={seen} onEdit={onCartao} />
        <MetaList panel={panel} seen={seen} onEdit={onMeta} onSaving={onSaving} />
        <Months months={seen.months} period={period} />
        <Shares title={period.state === "coming" ? "Por categoria" : "Gastos por categoria"} parts={seen.categories} period={period}>
          <a class="link" href={listOf(period, CATEGORIES)} data-of={CATEGORIES}>
            Editar categorias
          </a>
        </Shares>
        <Shares title="Gastos por pessoa" parts={seen.people} period={period} />
        <Shares title="Gastos por forma de pagamento" parts={seen.methods} period={period} />
      </div>
    </>
  );
}

/** Is there anything recorded or expected in it? */
const holds = ({ entries, income, spending }: Painel) => entries > 0 || income !== "0,00" || spending !== "0,00";

/** The button that adds a lançamento, and what became of it. */
export function Add({ panel, onAdd }: { panel: Panel; onAdd: () => void }) {
  const add = () => {
    panel.tell("");
    onAdd();
  };
  return (
    <>
      <p class="done" role="status">
        {panel.told}
      </p>
      <button type="button" class="main" onClick={add}>
        Adicionar lançamento
      </button>
    </>
  );
}

const goTo = (period: string) => swap(`#/painel/${period}`);
const listOf = (period: PeriodShown, of: string) => `#/painel/${period.text}/${of}`;

const AROUND = {
  month: ["Mês anterior", "Próximo mês"],
  week: ["Semana anterior", "Próxima semana"],
  year: ["Ano anterior", "Próximo ano"],
  dates: null, // nothing comes before or after two dates
};

/** To the period before and the one after, beside the name of this one. */
function Around({ period }: { period: PeriodShown }) {
  const names = AROUND[period.kind];
  if (!names) return null;
  return (
    <div class="around">
      <button type="button" class="icon" aria-label={names[0]} title={names[0]} onClick={() => goTo(period.earlier)}>
        <svg aria-hidden="true" viewBox="0 0 18 18" width="20" height="20">
          <path d="M11.5 3.5L6 9l5.5 5.5" />
        </svg>
      </button>
      <button type="button" class="icon" aria-label={names[1]} title={names[1]} onClick={() => goTo(period.later)}>
        <svg aria-hidden="true" viewBox="0 0 18 18" width="20" height="20">
          <path d="M6.5 3.5L12 9l-5.5 5.5" />
        </svg>
      </button>
    </div>
  );
}

/** Which period: a month, a week, a year or two dates. */
function Choice({ period }: { period: PeriodShown }) {
  const { kind } = period;
  const [dating, setDating] = useState(""); // the period that was open when "Datas" was chosen
  const dates = dating === period.text || kind === "dates";
  const kinds = [
    ["month", "Mês"],
    ["week", "Semana"],
    ["year", "Ano"],
  ] as const;
  return (
    <>
      <div class="choice" role="group" aria-label="Período">
        {kinds.map(([one, name]) => (
          <button
            type="button"
            aria-pressed={!dates && kind === one}
            onClick={() => (kind === one ? setDating("") : goTo(period[one]))}
          >
            {name}
          </button>
        ))}
        <button type="button" aria-pressed={dates} onClick={() => setDating(period.text)}>
          Datas
        </button>
      </div>
      {dates && <Dates period={period} onChoose={goTo} />}
    </>
  );
}

interface DatesProps {
  period: Pick<PeriodShown, "text" | "first" | "last">;
  onChoose: (period: string) => void;
}

export function Dates({ period, onChoose }: DatesProps) {
  const { text, first, last } = period;
  const [typed, setTyped] = useState({ text, first, last, error: "" });
  // Another period came, perhaps from another button: it starts from its dates.
  const now = typed.text === text ? typed : { text, first, last, error: "" };
  const choose = (event: Event) => {
    event.preventDefault();
    let error = "";
    if (!now.first || !now.last) error = "Escolha as duas datas.";
    else if (now.last < now.first) error = "A segunda data vem antes da primeira.";
    else onChoose(now.first === now.last ? now.first : `${now.first}..${now.last}`);
    setTyped({ ...now, error });
  };
  const limits = { type: "date", min: "1900-01-01", max: "2199-12-31" } as const;
  return (
    <form class="dates" noValidate onSubmit={choose}>
      <label>
        De
        <input {...limits} value={now.first} onInput={(e) => setTyped({ ...now, first: e.currentTarget.value })} />
      </label>
      <label>
        Até
        <input {...limits} value={now.last} onInput={(e) => setTyped({ ...now, last: e.currentTarget.value })} />
      </label>
      <button class="main">Ver</button>
      {now.error && (
        <p class="error" role="alert">
          {now.error}
        </p>
      )}
    </form>
  );
}

const BACK = { over: "voltou", running: "voltou", coming: "volta" };

/** What was spent or, when more came back in estornos, how much more, with the word for it. */
function Spending({ amount, state }: { amount: string; state: PeriodShown["state"] }) {
  return (
    <>
      {cameBack(amount) && `${BACK[state]} `}
      <span class="hidden">R$ </span>
      {positive(amount)}
    </>
  );
}

const SPENT = { over: "gastos", running: "gastos até agora", coming: "já comprometidos" };

/** Over a column there is no room for the cents, nor for all the figures of a very large amount: they are
 * in its name, and beside the title of the chart when somebody points at it. */
const rounded = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const short = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
function inShort(amount: string): string {
  const number = Number(positive(amount).replaceAll(".", "").replace(",", "."));
  return `${cameBack(amount) ? "+" : ""}${(number < 100_000 ? rounded : short).format(number)}`;
}

/** What was spent each month, as columns: past ones filled, coming ones pale, and in this one what is still
 * expected, pale, on top of what was spent. */
function Months({ months, period }: { months: MonthShown[]; period: PeriodShown }) {
  const strip = useRef<HTMLDivElement>(null);
  const [about, setAbout] = useState<string | null>(null); // the one being pointed at
  const isIn = ({ month }: MonthShown) =>
    period.kind !== "week" && period.first <= `${month}-01` && period.last >= `${month}-28`;
  const one = months.findIndex(({ month }) => month === period.month);
  const stop = one < 0 ? months.length - 1 : one; // of the Tab key; the arrows go on from it
  useLayoutEffect(() => {
    const box = strip.current!;
    const column = box.children[stop] as HTMLElement;
    box.scrollLeft = column.offsetLeft - (box.clientWidth - column.offsetWidth) / 2;
  }, [period.text, months.length]);

  const along = (event: KeyboardEvent) => {
    const columns = [...strip.current!.children] as HTMLElement[];
    const at = columns.indexOf(event.target as HTMLElement);
    const next = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: columns.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    columns[next]?.focus();
  };
  const pointed = months.find(({ month }) => month === about);
  return (
    <section>
      <div class="head">
        <h2 id="by-month">Gastos por mês</h2>
        <p class="note caption" aria-hidden="true">
          {pointed && pointedAt(pointed, BACK[pointed.state])}
        </p>
      </div>
      <div
        class="months"
        ref={strip}
        role="group"
        aria-labelledby="by-month"
        onKeyDown={along}
        onPointerLeave={() => setAbout(null)}
      >
        {months.map((shown, n) => (
          <button
            type="button"
            key={shown.month}
            class={`${shown.state}${cameBack(shown.spending) ? " below" : ""}`}
            tabIndex={n === stop ? 0 : -1}
            aria-pressed={isIn(shown)}
            onClick={() => goTo(shown.month)}
            onPointerEnter={() => setAbout(shown.month)}
            onFocus={() => setAbout(shown.month)}
            onBlur={() => setAbout(null)}
          >
            <span class="column">
              <span class="sum" aria-hidden="true">
                {inShort(shown.total)}
              </span>
              {shown.still_size > 0 && <span class="grown to-come" style={{ height: `${shown.still_size / 10}px` }} />}
              {shown.size > 0 && <span class="grown" style={{ height: `${shown.size / 10}px` }} />}
            </span>
            <span class="hidden">
              {cameBack(shown.spending)
                ? `${fullMonth(shown.month)}: ${BACK[shown.state]} R$ ${positive(shown.spending)}`
                : `${fullMonth(shown.month)}: ${shown.estimate && !shown.still ? "cerca de " : ""}R$ ${shown.spending} ${SPENT[shown.state]}`}
              {stillToGo(shown)}
            </span>
            <span aria-hidden="true">{shortMonth(shown.month)}</span>
            <span aria-hidden="true">{(n === 0 || shown.month.endsWith("-01")) && shown.month.slice(0, 4)}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

const WORDS = {
  over: { income: "Entrou", spending: "Saiu", back: "Voltou", left: "Sobrou", short: "Faltou" },
  running: {
    income: "Entrou",
    spending: "Saiu",
    back: "Voltou",
    left: "Sobra até agora",
    short: "Falta até agora",
  },
  coming: COMING_WORDS,
};

const COMING = "Próximos meses";
const savedName = (saved: string) => (saved.startsWith("-") ? "Tirado de metas" : "Guardado em metas");

function Summary({ seen: { period, today, income, spending, left, saved, coming } }: { seen: Painel }) {
  const words = WORDS[period.state];
  const rows = [
    {
      of: "spending",
      name: cameBack(spending) ? words.back : words.spending,
      amount: positive(spending),
    },
    { of: "income", name: words.income, amount: income },
    ...(saved ? [{ of: "saved", name: savedName(saved), amount: positive(saved) }] : []),
    { of: "left", name: left.startsWith("-") ? words.short : words.left, amount: positive(left) },
    ...(coming ? [{ of: "coming", name: COMING, amount: coming }] : []),
  ];
  const untilToday = period.state === "running" && period.first !== period.last;
  return (
    <ul class="card summary">
      {rows.map(({ of, name, amount }) => (
        <li key={of} class={of}>
          <a href={listOf(period, of)} data-of={of}>
            <span>
              {name}
              {of === "spending" && untilToday && ` até hoje, ${dayName(today, today)}`}
            </span>{" "}
            <b class={of === "spending" ? "largest" : ""} style={{ "--letters": amount.length }}>
              <Spending amount={amount} state="coming" />
            </b>
          </a>
        </li>
      ))}
    </ul>
  );
}

const HERE = { month: "neste mês", week: "nesta semana", year: "neste ano", dates: "nestas datas" };

function Empty({ period: { kind, state } }: { period: PeriodShown }) {
  return (
    <div class="nothing">
      <p>
        <b>
          {state === "coming" ? "Nada previsto" : "Nenhum lançamento"} {HERE[kind]}.
        </b>
      </p>
      <p class="note">
        {state === "over"
          ? "Faltou registrar algum? Escreva na conversa com o dia, como “dia 12 paguei 45 no mercado, no débito”."
          : state === "coming"
            ? "Os fixos e as parcelas aparecem aqui assim que forem registrados."
            : "Escreva na conversa o que gastou ou recebeu, como “mercado 120 no débito”, e aparece aqui."}
      </p>
    </div>
  );
}

interface SharesProps {
  title: string;
  parts: Share[];
  period: PeriodShown;
  children?: ComponentChildren; // what goes with the title
}

function Shares({ title, parts, period, children }: SharesProps) {
  if (!parts.length && !children) return null;
  return (
    <section>
      <div class="head">
        <h2>{title}</h2>
        {children}
      </div>
      {parts.length > 0 && (
        <ul class="shares" aria-label={title}>
          {parts.map(({ of, name, amount, size, estimate }) => (
            <li key={of}>
              <a href={listOf(period, of)} data-of={of}>
                <span>{name}</span>{" "}
                <b>
                  {estimate && "cerca de "}
                  <Spending amount={amount} state={period.state} />
                </b>
                {size > 0 && <span class="bar" style={{ "--part": `${size / 10}%` }} />}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- the lançamentos behind one ----------------------------------------------------------------------

function List({ panel, onEdit, onSaving }: Pick<PainelPageProps, "panel" | "onEdit" | "onSaving">) {
  const seen = panel.listed;
  const { list } = panel;
  if (!seen) {
    return (
      <>
        <h1 tabIndex={-1}>Lançamentos</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { entries, count, today, of, previstos, savings } = seen;
  const [amount, period] = [seen.amount!, seen.period!]; // a figure has them
  const { name, note } = figureName(seen);
  const estornos = entries.some(({ kind }) => kind === "refund");
  const spendings = seen.name !== null && !estornos; // and nothing else
  return (
    <>
      <h1 tabIndex={-1}>{name}</h1>
      <p class="total">
        {previstos.some(({ estimate }) => estimate) && "Cerca de "}
        {seen.name !== null || of === "coming" ? (
          <Spending amount={amount} state={of === "coming" ? "coming" : period.state} />
        ) : (
          <>
            <span class="hidden">R$ </span>
            {positive(amount)}
          </>
        )}
      </p>
      <p class="note">
        {periodName(period, today)}
        {(count > 0 || !(previstos.length || savings.length || of === "saved")) &&
          `, ${howMany(count, spendings || (of === "coming" && !estornos) ? "gasto" : "lançamento")}`}
        {previstos.length > 0 && `, ${howMany(previstos.length, "previsto")}`}
        {(savings.length > 0 || of === "saved") &&
          `, ${howMany(savings.length, "movimento")}${of === "saved" ? "" : " de metas"}`}
        {note && `. ${note}`}
        {estornos &&
          of !== "left" &&
          `. ${taken(cameBack(amount))}`}
      </p>
      {panel.chat.connected && <Problem of={list} />}
      <Foreseen {...{ previstos, today }} />
      <SavingLines {...{ savings, today, onSaving }} title={of === "saved" ? undefined : "Metas"} signed={of !== "saved"} />
      {(previstos.length > 0 || savings.length > 0) && count > 0 && <h2 class="recorded">Registrados</h2>}
      <Lines {...{ panel, seen, onEdit }} />
    </>
  );
}

/** The lines of a list, by day. In the full one, what is still to come is after all the others. */
export function Lines({ panel, seen, onEdit }: { panel: Panel; seen: Behind; onEdit: (what: Editable) => void }) {
  const { entries, count, today, of } = seen;
  const all = of === "all";
  const days = new Map<string, Entry[]>();
  for (const entry of panel.lines(seen)) {
    const same = days.get(entry.date);
    if (same) same.push(entry);
    else days.set(entry.date, [entry]);
  }
  const ahead = (day: string) => all && days.get(day)![0]!.coming;
  const latest = [...days.keys()].sort().reverse();
  const coming = latest.filter(ahead).reverse();
  const order = [...latest.filter((day) => !ahead(day)), ...coming];
  if (!order.length) return null;
  return (
    <>
      <ul class="entries" aria-label="Lançamentos">
        {order.flatMap((day) => [
          day === coming[0] && coming.length < order.length && (
            <li key="coming" class="day ahead-of-now">
              <span>{COMING}</span>
            </li>
          ),
          <li key={day} class="day">
            <span>{dayName(day, today)}</span>
          </li>,
          ...days.get(day)!.map((entry) => (
            <Line
              key={entry.number}
              entry={entry}
              onEdit={onEdit}
              onOpen={(number) => panel.hold(number)}
            />
          )),
        ])}
      </ul>
      {entries.length < count && (
        <div class="more">
          <p class="note">
            {all ? "Mostrando " : "Os "}
            {entries.length.toLocaleString("pt-BR")}
            {all ? " de " : " mais recentes de "}
            {count.toLocaleString("pt-BR")}. O total é de todos.
          </p>
          <button type="button" class="quiet" onClick={() => panel.showMore()}>
            Mostrar mais
          </button>
        </div>
      )}
    </>
  );
}

/** What the estornos did to a spending they are in. */
export const taken = (passed: boolean) =>
  passed ? "Os estornos (+) passaram do que foi gasto" : "Os estornos (+) já estão descontados";

export function howMany(count: number, what: string): string {
  if (count === 0) return `nenhum ${what}`;
  return `${count.toLocaleString("pt-BR")} ${what}${count === 1 ? "" : "s"}`;
}

const SAVED_NOTE = "O que foi guardado menos o que foi tirado. Não conta como gasto";

function figureName({ of, name, amount, period, entries, savings }: Behind): { name: string; note?: string } {
  const words = WORDS[period!.state];
  const saved = savings.some(({ what }) => what === "in") ? " e o que foi guardado em metas" : "";
  const freed = savings.some(({ what }) => what === "out");
  const ahead = aheadName(of, amount!, period!.state, freed ? " ou voltou" : "", saved);
  if (of === "saved") return { name: savedName(amount!), note: SAVED_NOTE };
  if (ahead) return ahead;
  if (of === "income") return { name: words.income };
  if (of === "spending") return { name: cameBack(amount!) ? words.back : words.spending };
  if (of === "coming") {
    return { name: COMING, note: "O que já está comprometido para depois deste mês. Não entra no que saiu até agora" };
  }
  if (of === "left") {
    const back = freed || entries.some(({ kind }) => kind === "refund") ? " ou voltou" : "";
    const less = `O que entrou${back} (+) menos o que saiu${saved}`;
    return { name: amount!.startsWith("-") ? words.short : words.left, note: less };
  }
  return { name: name! };
}
