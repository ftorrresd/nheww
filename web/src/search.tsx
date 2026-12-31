// The full list of lançamentos, in the Painel: looked through with words and filters. It is the list
// behind a figure (Lines in painel-page.tsx), of everything there is.
//
// What is looked for is in the address of the page, after the "#", so that "back" and a reload
// find it again. The program is told in the body of a request: words that people look for are in no
// address that a server writes down.
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { choices } from "./api";
import type { Behind, Choices, Search, ToDownload } from "./api-types";
import { REAIS } from "./amount";
import type { Editable } from "./entry";
import { Downloading, type Format, isFormat } from "./download";
import { Icon } from "./icons";
import { cameBack, type Panel, positive } from "./painel";
import { Dates, howMany, Lines, Problem, taken } from "./painel-page";
import { fullMonth, periodName } from "./periods";
import { DOWNLOAD, parts, swap, toDownload } from "./place";

/** What the address says, in place of a figure, for the full list. */
export const ALL = "lancamentos";
// In place of a period.
const ANY = "tudo";
const COMING = "proximos";
const NONE = "none"; // what has no categoria

const PAUSE = 250; // ms without a key before what was typed is looked for

type Name = "words" | "person" | "method" | "kind";
/** Of the categorias, a lançamento has all: each is in the address once more, "categoria=3&categoria=7". */
type Filters = Partial<Record<Name | "period", string>> & { categories?: string[] };
const IN_ADDRESS: Record<Name, string> = {
  words: "texto",
  person: "pessoa",
  method: "pagamento",
  kind: "tipo",
};
const CATEGORY = "categoria";
const names = Object.keys(IN_ADDRESS) as Name[];

/** The address of the list with these filters. */
export function placeOf({ period, categories = [], ...filters }: Filters): string {
  const query = new URLSearchParams();
  for (const one of categories) query.append(CATEGORY, one);
  for (const name of names) if (filters[name]) query.set(IN_ADDRESS[name], filters[name]);
  return `#/painel/${period || ANY}/${ALL}${query.size ? `?${query}` : ""}`;
}

/** The address of what nheww offers to download in the conversa: this list with its filters, and "Baixar" open over it. It is made
 * here, of what the program says, and never by the model. */
export function placeToDownload({ period, words, kind, categories, person, method, format }: ToDownload): string {
  const filters = { words, categories, kind: kind ?? "", person: person ?? "", method: method ?? "" };
  const place = placeOf({ period: period === "coming" ? COMING : period, ...filters });
  return `${place}${place.includes("?") ? "&" : "?"}${DOWNLOAD}=${format}`;
}

function filtersAt(period: string, query: string): Filters {
  const said = new URLSearchParams(query);
  const categories = [...new Set(said.getAll(CATEGORY).filter(Boolean))];
  const filters: Filters = { period: period === ANY ? "" : period, categories };
  for (const name of names) filters[name] = said.get(IN_ADDRESS[name]) ?? "";
  return filters;
}

/** The same, as the program is asked for it. */
export function wantedAt(address: string, query: string): Partial<Search> {
  const { period, words, categories, ...others } = filtersAt(address, query);
  const set = Object.entries(others).filter(([, value]) => value);
  return { period: period === COMING ? "coming" : period, words, categories, ...Object.fromEntries(set) };
}

interface FullListProps {
  panel: Panel;
  onEdit: (what: Editable) => void;
}

export function FullList({ panel, onEdit }: FullListProps) {
  const { period, query } = parts(panel.place);
  const filters = filtersAt(period, query);
  const { list } = panel;
  const seen = panel.listed;
  const other = list.answers !== list.wanted; // what was asked for is on its way
  const spell = seen ? when(filters.period, seen, panel.chat.day) : "";
  const some = Object.values(filters).some((value) => value?.length);
  const [downloading, setDownloading] = useState<Format>();
  const asked = toDownload(panel.place);
  useEffect(() => {
    if (asked === null) return;
    setDownloading(isFormat(asked) ? asked : "xlsx");
    swap(placeOf(filters)); // once: a reload or "back" shows the list
  }, [asked]);
  return (
    <>
      <h1 tabIndex={-1}>Lançamentos</h1>
      <Looking {...{ panel, filters }} />
      <Problem of={list} />
      {!seen && !list.problem && <p class="note">Carregando…</p>}
      {seen && (
        <div class={other ? "waiting" : ""} aria-busy={other && !list.problem}>
          <Sums seen={seen} when={spell}>
            {seen.count > 0 && (
              <button type="button" class="quiet" disabled={other} onClick={() => setDownloading("xlsx")}>
                Baixar
              </button>
            )}
          </Sums>
          <Waiting places={seen.pending} />
          {seen.count === 0 && (
            <div class="nothing">
              <p>
                <b>{some ? "Nenhum lançamento encontrado." : "Nenhum lançamento ainda."}</b>
              </p>
              {some && <p class="note">Tente outras palavras ou tire algum filtro.</p>}
            </div>
          )}
          <Lines {...{ panel, seen, onEdit }} />
          {downloading && !other && seen.count > 0 && (
            <Downloading
              wanted={wantedAt(period, query)}
              format={downloading}
              what={`${howMany(seen.count, "lançamento")} · ${spell}`}
              coming={filters.period !== COMING && COMING_SUMS.some((name) => seen.totals![name] !== null)}
              narrowed={!!filters.categories?.length || names.some((name) => filters[name])}
              onClose={() => setDownloading(undefined)}
            />
          )}
        </div>
      )}
    </>
  );
}

const SUMS = [
  ["spent", "Saiu"],
  ["received", "Entrou"],
  ["moved", "Transferências internas"],
  ["to_pay", "A vencer"],
  ["to_receive", "A receber"],
  ["to_move", "Transferências internas futuras"],
] as const;

const COMING_SUMS = ["to_pay", "to_receive", "to_move"] as const;

/** What a spending is called when more came back in estornos. */
const BACK: Record<string, string> = { spent: "Voltou", to_pay: "Volta nos próximos meses" };

/** The time that the sums are of: the Painel's are of one month. */
function when(period: string | undefined, { period: shown }: Behind, today: string): string {
  if (!period) return "Todo o período";
  return period === COMING || !shown ? "Próximos meses" : periodName(shown, today);
}

interface SumsProps {
  seen: Behind;
  when: string;
  children: ComponentChildren; // what can be done with all of it
}

/** What all that was found comes to. What is still to come is never in what went out. */
function Sums({ seen: { totals, count, entries }, when, children }: SumsProps) {
  const there = SUMS.filter(([name]) => totals![name] !== null);
  const estornos = entries.some(({ kind }) => kind === "refund");
  const passed = there.some(([name]) => cameBack(totals![name]!));
  return (
    <>
      <div class="count">
        <p class="note" role="status">
          {count > 0 && `${howMany(count, "lançamento")} · ${when}`}
          {estornos && `. ${taken(passed)}`}
        </p>
        {children}
      </div>
      {there.length > 0 && (
        <dl class="sums">
          {there.map(([name, label]) => (
            <div key={name} class={name}>
              <dt>{cameBack(totals![name]!) ? BACK[name] : label}</dt>
              <dd>
                {REAIS}
                {positive(totals![name]!)}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}

function Waiting({ places }: { places: number[] }) {
  if (!places.length) return null;
  return (
    <p class="passed">
      {places.length === 1
        ? "1 lançamento ainda espera um detalhe. Ele não está nesta lista nem no total."
        : `${places.length} lançamentos ainda esperam um detalhe. Eles não estão nesta lista nem no total.`}{" "}
      <a class="link" href={`#/mensagem/${places[0]}`}>Ver na conversa</a>
    </p>
  );
}

/** The words and the filters. Each one is in the address as soon as it is chosen, in the place of the
 * ones before, so that "back" leaves the list. */
function Looking({ panel, filters }: { panel: Panel; filters: Filters }) {
  const [offer, setOffer] = useState<Choices>();
  const [open, setOpen] = useState(() => !!filters.period || !!filters.categories?.length || names.some((name) => name !== "words" && filters[name]));
  const [dating, setDating] = useState(false); // two dates are being chosen
  const [typed, setTyped] = useState(filters.words ?? "");
  const looked = useRef(filters.words); // what the address got from here
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const field = useRef<HTMLInputElement>(null);

  // Only a filter needs them: without them the words still work.
  useEffect(() => void choices().then(setOffer, () => {}), [panel.chat.connected]);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (filters.words === looked.current) return;
    looked.current = filters.words; // another address was opened
    setTyped(filters.words ?? "");
  }, [filters.words]);

  const look = (change: Filters) => {
    clearTimeout(timer.current);
    const next = { ...filters, words: typed, ...change };
    looked.current = next.words;
    swap(placeOf(next));
  };
  const type = (words: string) => {
    setTyped(words);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => latest.current({ words }), PAUSE);
  };
  const latest = useRef(look);
  latest.current = look; // with the filters as they are when the time comes

  const today = panel.chat.day;
  const { period = "" } = filters;
  const isDates = /^\d{4}-\d\d-\d\d/.test(period);
  const dates = dating || isDates;
  const periods: [string, string][] = [["", "Qualquer dia"], ...usual(today), [COMING, "Próximos meses"]];
  const shown = panel.listed?.period;
  if (!dates && !periods.some(([text]) => text === period)) {
    periods.push([period, shown?.text === period ? periodName(shown, today) : period]);
  }
  periods.push([DATES, "Escolher datas"]);

  const { categories = [] } = filters;
  const known = (panel.categories.seen?.categories ?? []).map(({ id, name }): [string, string] => [String(id), name]);
  // Whoever chose one is offered a second. An address may have more, and each is shown.
  const offered = categories.length === 1 && categories[0] !== NONE ? [...categories, ""] : categories.length ? categories : [""];
  /** Another in the place of one, or none in it. What is without a categoria has no second one. */
  const choose = (at: number, value: string) => {
    const next = offered.map((one, place) => (place === at ? value : one));
    look({ categories: value === NONE ? [NONE] : next.filter((one) => one && one !== NONE) });
  };

  const selects: { name: Name; label: string; options: [string, string][] }[] = [
    {
      name: "person",
      label: "Pessoa",
      options: [
        ["", "Todas"],
        ...(offer?.people ?? []).map(({ id, name }): [string, string] => [String(id), name]),
        ["none", "Não informada"],
      ],
    },
    {
      name: "method",
      label: "Pagamento",
      options: [["", "Todos"], ...(offer?.methods ?? []).map(({ code, name }): [string, string] => [code, name])],
    },
    {
      name: "kind",
      label: "Tipo",
      options: [["", "Todos"], ["expense", "Gastos"], ["income", "Receitas"], ["transfer", "Transferências internas"], ["refund", "Estornos"]],
    },
  ];
  const active = selects.filter(({ name }) => filters[name]).length + categories.length + (period ? 1 : 0);
  return (
    <>
      <form
        class="looking"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          look({});
          field.current!.blur(); // the keyboard of a phone goes, and the list is seen
        }}
      >
        <label class="field search">
          <Icon of="search" size={18} />
          <span class="hidden">Buscar lançamentos</span>
          <input
            ref={field}
            type="search"
            value={typed}
            maxLength={200}
            placeholder="Loja, pessoa, descrição…"
            autocomplete="off"
            enterkeyhint="search"
            onInput={(event) => type(event.currentTarget.value)}
          />
        </label>
        <button type="button" class="link" aria-expanded={open} onClick={() => setOpen(!open)}>
          Filtros{active > 0 && ` (${active})`}
        </button>
        {active > 0 && (
          <button
            type="button"
            class="link"
            onClick={() => {
              setDating(false);
              swap(placeOf({ words: typed }));
            }}
          >
            Limpar filtros
          </button>
        )}
        {open && (
          <div class="filters">
            <label class="field">
              <span>Período</span>
              <select
                value={dates ? DATES : period}
                onChange={({ currentTarget: { value } }) => {
                  setDating(value === DATES);
                  if (value !== DATES) look({ period: value });
                }}
              >
                {periods.map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            {offered.map((one, at) => (
              <label class="field" key={at}>
                <span>{at ? "E também" : "Categoria"}</span>
                <select value={one} onChange={(event) => choose(at, event.currentTarget.value)}>
                  <option value="">{at ? "Nenhuma outra" : "Todas"}</option>
                  {known
                    .filter(([value]) => value === one || !categories.includes(value))
                    .map(([value, name]) => (
                      <option key={value} value={value}>
                        {name}
                      </option>
                    ))}
                  {at === 0 && <option value={NONE}>Sem categoria</option>}
                </select>
              </label>
            ))}
            {selects.map(({ name, label, options }) => (
              <label class="field" key={name}>
                <span>{label}</span>
                <select value={filters[name]} onChange={(event) => look({ [name]: event.currentTarget.value })}>
                  {options.map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        )}
      </form>
      {open && dates && (
        <Dates
          period={isDates ? datesOf(period) : { text: "", first: "", last: "" }}
          onChoose={(chosen) => look({ period: chosen })}
        />
      )}
    </>
  );
}

const DATES = "datas";

function datesOf(text: string) {
  const [first = "", last = first] = text.split("..");
  return { text, first, last };
}

/** This month, the last one, this year and the last one. */
function usual(today: string): [string, string][] {
  if (!today) return [];
  const [year, month] = today.split("-").map(Number) as [number, number];
  const before = month === 1 ? `${year - 1}-12` : `${year}-${String(month - 1).padStart(2, "0")}`;
  return [
    [today.slice(0, 7), fullMonth(today.slice(0, 7))],
    [before, fullMonth(before)],
    [String(year), String(year)],
    [String(year - 1), String(year - 1)],
  ];
}
