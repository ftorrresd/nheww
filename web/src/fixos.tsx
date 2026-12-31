// The fixos of the casa, and what each month expects of them: a previsto, which is no lançamento and in
// no figure until somebody says that it was paid. Its shape is hollow, like that of a
// lançamento that waits for a detail and of a parcela to come: its words tell which it is ("Previsto para…").
//
// Whoever confirms one sends the amount they had before them: when it is another one by then nothing
// is recorded, and they look again.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import {
  addFixo,
  changeFixo,
  choices,
  confirmPrevisto,
  dismissPrevisto,
  endFixo,
  expectPrevisto,
  takeOffer,
  unfit,
  why,
} from "./api";
import { Amount, wayOf } from "./amount";
import type { Choices, Fixo, FixoGiven, Fixos, Item, Previsto } from "./api-types";
import type { Chat } from "./chat";
import { Arrow } from "./entry";
import { Field } from "./field";
import { Frame, Gone, Listed, type OpenedProps } from "./form";
import { inOnePiece } from "./links";
import { roomFor, What } from "./meta";
import { Filing, MORE_THAN_ONE } from "./filing";
import { CategoryIcon } from "./icons";
import { Kind } from "./kind";
import type { Panel } from "./painel";
import { dayName, fullMonth, monthName, monthsBetween } from "./periods";

const LONGEST_NAME = 200;

// --- a previsto ------------------------------------------------------------------------------------

/** What is so of it, in words. */
export function stateOf(one: Previsto, today: string): string {
  if (one.state === "confirmed") return `${capital(dayOf(one, today))}, confirmado${one.by ? ` por ${one.by}` : ""}`;
  if (one.state === "dismissed") return `Não teve em ${monthName(one.month)}`;
  if (one.date === today) return "Previsto para hoje";
  const day = one.month === today.slice(0, 7) ? `o ${dayOf(one, today)}` : dayName(one.date, today);
  if (one.date > today) return `Previsto para ${day}`;
  return `${one.kind === "income" ? "Ainda não caiu" : "Atrasado"}: era para ${day}`;
}

const dayOf = ({ date }: Previsto, today: string) =>
  date.slice(0, 7) === today.slice(0, 7) ? `dia\u00a0${Number(date.slice(8))}` : dayName(date, today);
const capital = (text: string) => text[0]!.toUpperCase() + text.slice(1);

export const amountSaid = ({ amount, estimate }: Previsto) =>
  `${estimate ? "cerca de " : ""}R$ ${amount}`;

const STATES = { waiting: "Previsto", confirmed: "Registrado", dismissed: "Não teve" };

interface PrevistoLineProps {
  one: Previsto;
  today: string;
  folded?: boolean; // what can be done to it shows once it is opened
  children?: ComponentChildren; // what every item of the conversa has
}

/** One line, with what somebody can say of it. */
export function PrevistoLine({ one, today, folded = false, children }: PrevistoLineProps) {
  const [open, setOpen] = useState(false);
  const can = one.state === "dismissed" || (one.state === "waiting" && one.soon);
  const line = (
    <>
      <Kind of={one.kind} category={one.categories[0]} state={one.state === "waiting" ? "expected" : one.state === "dismissed" && "out"} is={STATES[one.state]} />
      <What name={one.name} rest={[stateOf(one, today)]} />
      {one.state !== "dismissed" && (
        <Amount
          of={one.amount}
          way={wayOf(one.kind)}
          says={one.kind === "income" && "a receber"}
          about={one.estimate}
        />
      )}
    </>
  );
  return (
    <div class="line">
      {folded && can ? (
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {line}
          <Arrow />
        </button>
      ) : (
        <div class="row">{line}</div>
      )}
      {/* Another one, with nothing begun, once it changes. */}
      {can && (open || !folded) && <Actions key={`${one.state} ${one.amount}`} one={one} today={today} />}
      {children}
    </div>
  );
}

/** Whoever of the casa is first says what became of it. */
function Actions({ one, today }: Pick<PrevistoLineProps, "one" | "today">) {
  const [asking, setAsking] = useState(false);
  const [amount, setAmount] = useState("");
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const start = useRef<HTMLButtonElement>(null);
  const came = one.kind === "income";
  useLayoutEffect(() => {
    if (asking) input.current?.focus();
  }, [asking]);

  /** Done, it stays busy until the line is another one, which the live feed brings. */
  async function act(what: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setWrong(undefined);
    try {
      await what();
    } catch (problem) {
      setWrong({ field: unfit(problem), error: why(problem) });
      if (unfit(problem)) input.current?.focus();
      setBusy(false);
    }
  }
  const which = { fixo: one.fixo, month: one.month };
  const record = (real?: string) =>
    act(() => confirmPrevisto({ ...which, seen: one.amount, ...(real !== undefined && { amount: real }) }));
  const problem = wrong && !wrong.field && (
    <p class="error" role="alert">
      {wrong.error}
    </p>
  );
  if (one.state === "dismissed") {
    return (
      <div class="asks">
        <div class="answers">
          <button type="button" aria-disabled={busy} onClick={() => act(() => expectPrevisto(which))}>
            Desfazer
          </button>
        </div>
        {problem}
      </div>
    );
  }
  if (asking) {
    return (
      <form
        class="asks"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void record(amount);
        }}
      >
        <Field
          label={came ? "Quanto caiu?" : "Quanto foi?"}
          value={amount}
          onValue={setAmount}
          input={input}
          maxLength={30}
          inputMode="decimal"
          placeholder="0,00"
          error={wrong?.field ? wrong.error : undefined}
          autocomplete="off"
        />
        {problem}
        <div class="answers">
          <button type="submit" class="main" aria-disabled={busy}>
            Registrar
          </button>
          <button
            type="button"
            onClick={() => {
              setAsking(false);
              setWrong(undefined);
              requestAnimationFrame(() => start.current?.focus());
            }}
          >
            Cancelar
          </button>
        </div>
      </form>
    );
  }
  return (
    <div class="asks">
      <div class="answers" role="group" aria-label={one.name}>
        <button
          type="button"
          class="main"
          ref={start}
          aria-disabled={busy}
          onClick={() => (one.estimate ? setAsking(true) : void record())}
        >
          {came ? "Já caiu" : "Já paguei"}
        </button>
        <button type="button" aria-disabled={busy} onClick={() => act(() => dismissPrevisto(which))}>
          {one.month === today.slice(0, 7) ? "Não teve este mês" : `Não teve em ${monthName(one.month)}`}
        </button>
      </div>
      {problem}
    </div>
  );
}

const LOOKS = { waiting: " expects", confirmed: "", dismissed: " excluded" };

// --- in the Painel ---------------------------------------------------------------------------------

/** What the fixos give in a month, and in this one what is late from the ones before. */
export function Expected({ previstos, today }: { previstos: Previsto[]; today: string }) {
  if (!previstos.length)
    return <p class="note">O que vocês pagam ou recebem todo mês, como aluguel, luz e salário.</p>;
  return (
    <>
      {previstos.some(({ state, month }) => state === "waiting" && month <= today.slice(0, 7)) && (
        <p class="note">Só conta como gasto ou receita depois que alguém confirma ou que aparece no extrato.</p>
      )}
      <ul class="entries expected-ones" aria-label="Fixos">
        {previstos.map((one) => (
          <li key={`${one.fixo} ${one.month}`} class={`message entry${LOOKS[one.state]}`}>
            <PrevistoLine {...{ one, today }} folded />
          </li>
        ))}
      </ul>
    </>
  );
}

const about = ({ varies, amount }: Fixo) => `${varies ? "cerca de " : ""}R$ ${amount}`;

/** What is going to be another way. */
function ahead({ first, last, changes }: Fixo, today: string): string {
  const said = [
    first > today.slice(0, 7) && `Começa em ${monthsBetween([first])}`,
    changes && `Muda em ${monthsBetween([changes])}`,
    last && `Termina em ${monthsBetween([last])}`,
  ];
  return said.filter(Boolean).join(". ");
}

/** The page where they are kept. */
export function FixoList({ panel }: { panel: Panel }) {
  const { seen } = panel.fixos;
  const [open, setOpen] = useState<number | "new">();
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  const show = (which: number | "new") => {
    setDone("");
    setOpen(which);
  };
  const close = () => {
    setOpen(undefined);
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  };
  return (
    <>
      <h1 tabIndex={-1} ref={heading}>
        Fixos
      </h1>
      <p class="note">
        O que vocês pagam ou recebem todo mês. No dia, aparece na conversa para alguém confirmar.
      </p>
      <p class="done" role="status">
        {done}
      </p>
      {seen ? (
        <>
          <button type="button" class="main" onClick={() => show("new")}>
            Novo fixo
          </button>
          {seen.fixos.length > 0 && (
            <ul class="kept-list" aria-label="Fixos">
              {seen.fixos.map((one) => (
                <li key={one.id}>
                  <button type="button" onClick={() => show(one.id)}>
                    <CategoryIcon of={one.categories[0] ?? one.name} />
                    <b style={{ "--room": roomFor(one.name) }}>{one.name}</b>{" "}
                    <span class="amount">
                      {one.kind === "income" && "+"}
                      {inOnePiece(about(one))}
                    </span>{" "}
                    <span class="note">
                      Todo dia {one.day}
                      {ahead(one, seen.today) && `. ${ahead(one, seen.today)}`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        !panel.fixos.problem && <p class="note">Carregando…</p>
      )}
      {open !== undefined && seen && (
        <FixoDialog
          one={open === "new" ? null : seen.fixos.find(({ id }) => id === open)}
          today={seen.today}
          onList={(list, said) => {
            panel.fixos.take(list);
            setDone(said);
          }}
          onClose={close}
        />
      )}
    </>
  );
}

/** The form of one that a line of the conversa is about (opening.tsx). */
export function FixoOpened({ panel, id, onClose }: OpenedProps) {
  return (
    <Listed all={panel.fixos} onClose={onClose}>
      {({ seen, close }) => (
        <FixoDialog
          one={seen.fixos.find((one) => one.id === id)}
          today={seen.today}
          onList={(list) => panel.fixos.take(list)}
          onClose={close}
        />
      )}
    </Listed>
  );
}

interface DialogProps {
  one: Fixo | null | undefined; // null: a new one; undefined: it ended
  today: string;
  onList: (list: Fixos, said: string) => void;
  onClose: () => void;
}

function FixoDialog({ one, today, onList, onClose }: DialogProps) {
  const [ending, setEnding] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  const close = () => dialog.current!.close();
  const finish = (now: Fixos, said = "") => {
    onList(now, said);
    close();
  };
  let title = one === null ? "Novo fixo" : "Editar fixo";
  if (ending && one) title = `Encerrar ${one.name}`;
  return (
    <Frame {...{ dialog, title, onClose }} step={ending}>
      {one === undefined ? (
        <Gone said="Alguém já encerrou este fixo." onClose={close} />
      ) : ending && one ? (
        <End one={one} today={today} onDone={finish} onBack={() => setEnding(false)} />
      ) : (
        <FixoForm one={one} today={today} onDone={finish} onCancel={close}>
          {one && (
            <div class="actions">
              <button type="button" class="danger" onClick={() => setEnding(true)}>
                Encerrar
              </button>
            </div>
          )}
        </FixoForm>
      )}
    </Frame>
  );
}

/** `count` months from one on, up to `last`. */
function monthsFrom(month: string, last: string | null, count = 13): string[] {
  const [year, number] = month.split("-").map(Number);
  return Array.from({ length: count }, (_, n) =>
    new Date(Date.UTC(year!, number! - 1 + n, 1)).toISOString().slice(0, 7),
  ).filter((one) => !last || one <= last);
}

const later = (one: string, other: string) => (one > other ? one : other);

interface MonthFieldProps {
  label: string;
  value: string;
  months: string[];
  onValue: (month: string) => void;
  note?: string;
}

function MonthField({ label, value, months, onValue, note }: MonthFieldProps) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      <select
        id={id}
        value={value}
        aria-describedby={note && `${id}-note`}
        onChange={(event) => onValue(event.currentTarget.value)}
      >
        {months.map((month) => (
          <option key={month} value={month}>
            {fullMonth(month)}
          </option>
        ))}
      </select>
      {note && (
        <p id={`${id}-note`} class="note">
          {note}
        </p>
      )}
    </div>
  );
}

interface FormProps {
  one: Fixo | null;
  today: string;
  onDone: (list: Fixos, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function FixoForm({ one, today, onDone, onCancel, children }: FormProps) {
  const now = today.slice(0, 7);
  const [kind, setKind] = useState<Fixo["kind"]>(one?.kind ?? "expense");
  // Only what was typed: the rest is as it is now, also when the other person changes it meanwhile.
  const [typed, setTyped] = useState<Partial<FixoGiven>>({});
  const [offer, setOffer] = useState<Choices>();
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const fields = { name: useRef<HTMLInputElement>(null), amount: useRef<HTMLInputElement>(null), counterparty: useRef<HTMLInputElement>(null) };
  const id = useId();
  useEffect(() => {
    choices().then(setOffer, (problem: unknown) => setWrong({ error: why(problem) }));
  }, []);

  const day = typed.day ?? one?.day ?? 1;
  const passed = !one && !typed.month && `${now}-${String(day).padStart(2, "0")}` < today;
  const months = monthsFrom(one ? later(now, one.first) : now, one?.last ?? null);
  const value: FixoGiven = {
    name: one?.name ?? "",
    amount: one?.amount ?? "",
    varies: one?.varies ?? false,
    counterparty: one?.counterparty ?? "",
    categories: one?.categories ?? [],
    ...typed,
    day,
    month: typed.month ?? months[passed ? 1 : 0]!,
  };
  const set = (given: Partial<FixoGiven>) => setTyped({ ...typed, ...given });
  const errorOf = (field: string) => (wrong?.field === field ? wrong.error : undefined);
  const income = kind === "income";

  async function save(event: Event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setWrong(undefined);
    try {
      const list = await (one ? changeFixo(one.id, value) : addFixo({ ...value, kind }));
      onDone(list, one ? "" : `${value.name} agora é um fixo.`);
    } catch (problem) {
      setWrong({ field: unfit(problem), error: why(problem) });
      setBusy(false);
    }
  }
  useLayoutEffect(() => {
    if (wrong?.field) form.current!.querySelector<HTMLElement>(`[aria-invalid=true], [name=${wrong.field}]`)?.focus();
  }, [wrong]);

  return (
    <form method="post" noValidate ref={form} onSubmit={save}>
      <Field
        label="Valor"
        look="amount-field"
        hint={value.varies ? "Mais ou menos quanto é." : undefined}
        value={value.amount}
        onValue={(amount) => set({ amount })}
        input={fields.amount}
        maxLength={30}
        inputMode="decimal"
        placeholder="0,00"
        error={errorOf("amount")}
        autocomplete="off"
      />
      <div class="scope varies">
        <label>
          <input
            type="checkbox"
            checked={value.varies}
            onChange={(event) => set({ varies: event.currentTarget.checked })}
          />
          O valor muda todo mês
        </label>
      </div>
      {!one && (
        <fieldset class="scope">
          <legend>O que é</legend>
          <div class="ones">
            {(["expense", "income"] as const).map((which) => (
              <label key={which}>
                <input type="radio" name={id} checked={kind === which} onChange={() => setKind(which)} />
                {which === "expense" ? "Um gasto" : "Uma receita"}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      <Field
        label="Nome"
        hint={income ? "Como “Salário”." : "Como “Aluguel” ou “Luz”."}
        value={value.name}
        onValue={(name) => set({ name })}
        input={fields.name}
        maxLength={LONGEST_NAME}
        error={errorOf("name")}
        autocomplete="off"
      />
      <Field
        label={income ? "Quem paga" : "Quem recebe"}
        value={value.counterparty}
        onValue={(counterparty) => set({ counterparty })}
        input={fields.counterparty}
        maxLength={LONGEST_NAME}
        error={errorOf("counterparty")}
        autocomplete="off"
      />
      <div
        class="field"
        role="group"
        aria-labelledby={`${id}-categories`}
        aria-describedby={`${id}-more${errorOf("categories") ? ` ${id}-wrong` : ""}`}
      >
        <span class="label" id={`${id}-categories`}>
          Categorias
        </span>
        <Filing
          name="categories"
          value={value.categories ?? []}
          usual={offer?.categories ?? []}
          had={one?.categories}
          onChoose={(categories) => set({ categories })}
        />
        <p id={`${id}-more`} class="note">
          {MORE_THAN_ONE}
        </p>
        {errorOf("categories") && (
          <p id={`${id}-wrong`} class="error" role="alert">
            {errorOf("categories")}
          </p>
        )}
      </div>
      <div class="field">
        <label for={`${id}-day`}>Dia do mês</label>
        <select
          id={`${id}-day`}
          value={day}
          aria-describedby={day > 28 ? `${id}-short` : undefined}
          onChange={(event) => set({ day: Number(event.currentTarget.value) })}
        >
          {Array.from({ length: 31 }, (_, n) => (
            <option key={n} value={n + 1}>
              {n + 1}
            </option>
          ))}
        </select>
        {day > 28 && (
          <p id={`${id}-short`} class="note">
            Nos meses mais curtos, fica no último dia.
          </p>
        )}
      </div>
      <MonthField
        label={one ? "Vale a partir de" : "Começa em"}
        value={value.month}
        months={months}
        onValue={(month) => set({ month })}
        note={
          one
            ? one.changes
              ? `Os meses anteriores ficam como estão. Já tinha uma mudança marcada para ${monthsBetween([one.changes])}: esta entra no lugar dela.`
              : "Os meses anteriores ficam como estão."
            : undefined
        }
      />
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Salvando…" : "Salvar"}
        </button>
        <button type="button" onClick={onCancel}>
          Cancelar
        </button>
      </div>
      {children}
    </form>
  );
}

interface EndProps {
  one: Fixo;
  today: string;
  onDone: (list: Fixos, said: string) => void;
  onBack: () => void;
}

function End({ one, today, onDone, onBack }: EndProps) {
  const months = monthsFrom(later(today.slice(0, 7), one.first), one.last);
  const [month, setMonth] = useState(months[1] ?? months[0]!);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function end() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await endFixo(one.id, month), `${one.name} sai dos fixos a partir de ${monthsBetween([month])}.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <MonthField label="Não tem mais a partir de" value={month} months={months} onValue={setMonth} />
      <p>O que já está registrado não muda.</p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={end}>
          Encerrar
        </button>
      </div>
    </div>
  );
}

// --- in the conversa ---------------------------------------------------------------------------------

const VERBS = { create: "Criar", change: "Mudar", end: "Encerrar" };

/** The button that nheww places when it is asked for a fixo, or for a change to one: a person presses
 * it, and to end one confirms too. */
export function FixoOffer({ item, what }: { item: Item; what: NonNullable<Item["fixo"]> }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const start = useRef<HTMLButtonElement>(null);
  const stay = useRef<HTMLButtonElement>(null);
  const back = useRef(false);
  const id = useId();
  useEffect(() => {
    if (asking) stay.current?.focus();
    else if (back.current) start.current?.focus();
    back.current = asking;
  }, [asking]);

  async function take(accepted: boolean) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await takeOffer({ place: item.id, accepted }); // and the message becomes another one
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  const problem = error && (
    <p class="error" role="alert">
      {error}
    </p>
  );
  if (asking) {
    return (
      <div
        class="leaving"
        role="alertdialog"
        aria-label="Encerrar o fixo?"
        aria-describedby={id}
        onKeyDown={(event) => event.key === "Escape" && setAsking(false)}
      >
        <p id={id}>O que já está registrado não muda.</p>
        {problem}
        <div>
          <button type="button" class="main" ref={stay} onClick={() => setAsking(false)}>
            Não encerrar
          </button>
          <button type="button" class="danger" aria-disabled={busy} onClick={() => take(true)}>
            Encerrar
          </button>
        </div>
      </div>
    );
  }
  return (
    <div class="answers">
      <button
        type="button"
        class="main"
        ref={start}
        aria-disabled={busy}
        onClick={() => (what === "end" ? setAsking(true) : void take(true))}
      >
        {VERBS[what]}
      </button>
      <button type="button" aria-disabled={busy} onClick={() => take(false)}>
        Agora não
      </button>
      {problem}
    </div>
  );
}

/** What it says in short, wherever another item refers to it. */
export const previstoSaid = (one: Previsto, chat: Chat) =>
  one.state === "dismissed"
    ? `não teve em ${monthName(one.month)}`
    : `${amountSaid(one)}, ${lower(stateOf(one, chat.day))}`;
const lower = (text: string) => text[0]!.toLowerCase() + text.slice(1);
