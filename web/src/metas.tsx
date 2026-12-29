// The metas: what the casa saves for, in the Painel, the page of one, its form, and the money put into it
// ("in") or taken out ("out"), which is a line of its own in the conversa and in the lists and is no
// lançamento. What is saved, what is missing and what each month needs is worked out by the program (metas.py).
//
// The forms are as the one of a cota (cotas.tsx): they hold what they are about as it is now and, apart from
// it, only what the person typed.
import type { ComponentChildren, RefObject } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import {
  addMeta,
  addSaving,
  changeMeta,
  correctSaving,
  excludeSaving,
  metaDetail,
  metaNow,
  removeMeta,
  restoreSaving,
  savingDetail,
  savingNow,
  savingsAlike,
  unfit,
  why,
} from "./api";
import type { Behind, MetaBehind, Metas, MetaShown, Painel, SavingDetail, SavingShown } from "./api-types";
import { dayAndHour, hourOf, really } from "./clock";
import { useAttention } from "./edit";
import { Arrow, by, Excluding, HistoryItem } from "./entry";
import { CHOOSE_FIRST, Chips, changedMeanwhile, Field } from "./field";
import { Kind } from "./kind";
import { inOnePiece } from "./links";
import { Meta } from "./meta";
import type { Panel } from "./painel";
import { Problem } from "./painel-page";
import { dayName, fullDay, monthName } from "./periods";
import { shorten } from "./quote";
import { inTheMiddle } from "./update";

/** What the form of the money is opened with: what was recorded already, or the meta it goes into or comes
 * out of. `typed`: what the person had written, when that turned out to be recorded already. */
export type Moving = { number: number; typed?: Partial<Moved> } | { meta: number; what: SavingShown["what"] };

// --- the address of one --------------------------------------------------------------------------------------

/** What the address says in place of a period: a meta is of no month. */
const META = "meta";
/** Of an address, or of what the list is asked for. */
export const inMeta = (place: string) => place.replace("#/painel/", "").startsWith(`${META}/`);

/** What is in a meta, as a list of the Painel. */
export type MetaList = Behind & { meta: MetaBehind };

export async function metaAt(id: string): Promise<MetaList> {
  const found = await metaDetail(id);
  const { ledger, today, savings, meta } = found;
  return {
    ...{ ledger, today, savings, name: meta.name, meta: found, amount: meta.saved, of: META },
    ...{ period: null, totals: null, pending: [], previstos: [], entries: [], count: 0 },
  };
}

// --- in words -------------------------------------------------------------------------------------------------

/** How far it is, and what it asks of each month. */
function Says({ one, today }: { one: MetaShown; today: string }) {
  const { missing, until, state, per_month, this_month, from_next } = one;
  if (state === "reached") return <b>Meta alcançada</b>;
  const day = until && dayName(until, today);
  if (state === "late") {
    return (
      <>
        <b>O dia {day} já passou</b>, e faltam {inOnePiece(`R$ ${missing}`)}.
      </>
    );
  }
  const lacks = `Faltam R$ ${missing}${day ? ` até ${day}` : ""}.`;
  let each = "";
  if (from_next) each = `Vocês já guardaram a parte deste mês. Nos próximos, são R$ ${per_month} por mês.`;
  else if (per_month && this_month !== missing) {
    each =
      this_month === per_month
        ? `Guarde R$ ${per_month} por mês para chegar lá.`
        : `São R$ ${per_month} por mês, e neste mês ainda faltam R$ ${this_month}.`;
  }
  return <>{inOnePiece([lacks, each].filter(Boolean).join(" "))}</>;
}

/** Under its amount, where the meta is named above. */
function movedSaid({ closing, what }: SavingShown): string {
  if (closing) return "Meta removida";
  return what === "in" ? "Guardado na meta" : "Tirado da meta";
}

const lower = (text: string) => text[0]!.toLowerCase() + text.slice(1);

/** In short, for whatever refers to it (quote.ts). */
export function savingSaid(one: SavingShown): string {
  return `R$ ${one.amount}, ${lower(movedSaid(one))}${one.excluded ? ", excluído" : ""}`;
}

/** Which way the money went: "guardado na", and then the meta. */
export const movedWay = ({ what }: SavingShown) => (what === "in" ? "guardado na" : "tirado da");

/** In the names of its buttons. */
export const movementOf = (one: SavingShown) =>
  `que foi ${movedWay(one)} meta ${shorten(one.name, 60)}, R$ ${one.amount}`;

// --- in the Painel ----------------------------------------------------------------------------------------------

interface MetaListProps {
  panel: Panel;
  seen: Painel;
  onEdit: (which: number | "new") => void;
  onSaving: (what: Moving) => void;
}

/** The part of the Painel with the metas as they are now. A month that is not this one does not have it. */
export function MetaList({ panel, seen: { metas, today }, onEdit, onSaving }: MetaListProps) {
  const id = useId();
  if (!metas) return null;
  const edit = (which: number | "new") => {
    panel.tellOfMeta("");
    onEdit(which);
  };
  return (
    <section class="metas" aria-labelledby={id}>
      <div class="head">
        <h2 id={id}>Metas</h2>
        <button type="button" class="link" onClick={() => edit("new")}>
          Nova meta
        </button>
      </div>
      <p class="done" role="status">
        {panel.metaSaid}
      </p>
      {metas.length === 0 && (
        <p class="note">
          Crie uma meta para o que vocês querem juntar, como uma viagem ou uma reserva. O que vocês guardarem nela não
          conta como gasto, mas sai do que sobra no mês.
        </p>
      )}
      {metas.map((one) => (
        <div key={one.id} class="one-meta" role="group" aria-label={one.name}>
          <div class="head">
            <h3>{one.name}</h3>
            <button type="button" class="link" aria-label={`Editar a meta ${one.name}`} onClick={() => edit(one.id)}>
              Editar
            </button>
          </div>
          <p class="so-far">
            <b>
              <span class="hidden">R$ </span>
              {one.saved}
            </b>{" "}
            <span>
              de <span class="hidden">R$ </span>
              {one.amount}
            </span>
          </p>
          <Progress one={one} />
          <p class="note">
            <Says one={one} today={today} />
          </p>
          <PutOrTake {...{ panel, one, onSaving }}>
            <a class="link" href={`#/painel/${META}/${one.id}`} data-of={String(one.id)} aria-label={`Histórico da meta ${one.name}`}>
              Histórico
            </a>
          </PutOrTake>
        </div>
      ))}
    </section>
  );
}

/** All it says is in words beside it. */
const Progress = ({ one }: { one: MetaShown }) => (
  <span class="meter" aria-hidden="true">
    <span class="used" style={{ width: `${one.size / 10}%` }} />
  </span>
);

interface PutOrTakeProps {
  panel: Panel;
  one: MetaShown;
  onSaving: (what: Moving) => void;
  children?: ComponentChildren;
}

function PutOrTake({ panel, one, onSaving, children }: PutOrTakeProps) {
  const open = (what: SavingShown["what"]) => {
    panel.tellOfMeta("");
    onSaving({ meta: one.id, what });
  };
  return (
    <div class="moves">
      <button type="button" class="quiet" aria-label={`Guardar na meta ${one.name}`} onClick={() => open("in")}>
        Guardar
      </button>
      {one.saved !== "0,00" && (
        <button type="button" class="quiet" aria-label={`Tirar da meta ${one.name}`} onClick={() => open("out")}>
          Tirar
        </button>
      )}
      {children}
    </div>
  );
}

// --- the page of one ----------------------------------------------------------------------------------------------

export function MetaPage({ panel, onSaving }: { panel: Panel; onSaving: (what: Moving) => void }) {
  const { list } = panel;
  const seen = panel.listed;
  if (!seen || !("meta" in seen)) {
    return (
      <>
        <h1 tabIndex={-1}>Meta</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { today, savings } = seen;
  const one = seen.meta.meta;
  return (
    <div class="metas">
      <h1 tabIndex={-1}>{one.name}</h1>
      <p class="total">
        <span class="hidden">R$ </span>
        {one.saved}
      </p>
      <p class="note">Guardado até agora, para uma meta de R$&nbsp;{one.amount}</p>
      <Progress one={one} />
      <p class="note">
        <Says one={one} today={today} />
      </p>
      <PutOrTake {...{ panel, one, onSaving }} />
      <p class="done" role="status">
        {panel.metaSaid}
      </p>
      {panel.chat.connected && <Problem of={list} />}
      {savings.length === 0 && <p class="nothing">Ainda não tem dinheiro nesta meta.</p>}
      <SavingLines {...{ savings, today, onSaving }} alone />
    </div>
  );
}

// --- its lines ------------------------------------------------------------------------------------------------------

interface SavingLinesProps {
  savings: SavingShown[]; // the latest first
  today: string;
  title?: string; // when there is something else on the page
  alone?: boolean; // all of one meta, which is named above
  signed?: boolean; // behind what is left, which grows with what was taken out: that has a "+" there
  onSaving: (what: Moving) => void;
}

/** In a list of the Painel, by day. One that is excluded there stays, so that it can be undone. */
export function SavingLines({ savings, today, title, alone = false, signed = false, onSaving }: SavingLinesProps) {
  const [gone, setGone] = useState<SavingShown[]>([]);
  const lines = [...savings];
  for (const one of gone) {
    if (savings.some(({ number }) => number === one.number)) continue;
    const after = lines.findIndex(
      ({ date, number }) => date < one.date || (date === one.date && number < one.number),
    );
    lines.splice(after < 0 ? lines.length : after, 0, one);
  }
  if (!lines.length) return null;
  const list = (
    <ul class="entries" aria-label="Metas">
      {lines.flatMap((one, n) => [
        one.date !== lines[n - 1]?.date && (
          <li key={one.date} class="day">
            <span>{dayName(one.date, today)}</span>
          </li>
        ),
        <SavingLine
          key={one.number}
          {...{ one, alone, signed, onSaving }}
          onExclude={(now) => setGone((had) => [...had.filter(({ number }) => number !== now.number), now])}
        />,
      ])}
    </ul>
  );
  if (!title) return list;
  return (
    <section>
      <h2>{title}</h2>
      {list}
    </section>
  );
}

interface SavingLineProps {
  one: SavingShown;
  alone?: boolean;
  signed?: boolean;
  by?: string | null; // who did it in the app: "Você", "Ana"
  day?: string | null; // when it is not the one it was told on
  look?: string;
  place?: number; // in the conversa
  reactions?: ComponentChildren;
  onSaving: (what: Moving) => void;
  onExclude?: (now: SavingShown) => void;
  children?: ComponentChildren; // what is beside it
}

/** One line, which opens to show the rest of it, as that of a lançamento does. */
export function SavingLine(props: SavingLineProps) {
  const { one, alone, signed, by, day, look = "", place, reactions, onSaving, onExclude, children } = props;
  const [open, setOpen] = useState(false);
  const { name, what, amount, person, excluded, edited, closing } = one;
  const adds = signed && what === "out";
  const did = closing ? "removeu" : what === "in" ? "guardou" : "tirou";
  const state = excluded ? "excluído" : edited && "atualizado";
  return (
    <li class={`message entry saving${excluded ? " excluded" : ""}${look}`} data-place={place} tabIndex={-1}>
      <div class="line">
        {by && (
          <p class="by">
            {by} {did}
          </p>
        )}
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Kind of="saving" hollow={excluded} is={excluded ? "Excluído" : "Registrado"} />
          <span class="what">
            <b>{alone ? (what === "in" ? "Guardado" : "Tirado") : name}</b>{" "}
            <Meta day={day} rest={[alone ? person : day ? lower(movedSaid(one)) : movedSaid(one), state]} />
          </span>
          <span class="amount">
            <span class="hidden">{adds && "voltou, "}R$ </span>
            {adds && <span aria-hidden="true">+</span>}
            {amount}
          </span>
          <Arrow />
        </button>
        {open && <SavingDetails {...{ one, onSaving, onExclude }} />}
        {reactions}
      </div>
      {children}
    </li>
  );
}

function SavingDetails({ one, onSaving, onExclude }: Pick<SavingLineProps, "one" | "onSaving" | "onExclude">) {
  const [detail, setDetail] = useState<SavingDetail>();
  const [error, setError] = useState("");
  const { number, revision, what, name, fixed, closing } = one;
  const into = what === "in";
  useEffect(() => {
    let current = true;
    savingDetail(number).then(
      (found) => {
        if (!current) return;
        setDetail(found);
        setError("");
      },
      (problem: unknown) => current && setError(why(problem)),
    );
    return () => {
      current = false;
    };
  }, [number, revision, fixed]);

  const [first, ...later] = detail?.history ?? [];
  const recorded = first?.done === "registrado" ? first : undefined;
  const history = recorded ? later : (detail?.history ?? []);
  const rows = [
    ["Meta", name],
    ["Data", fullDay(one.date)],
    ...(one.time ? [["Hora", one.time]] : []),
    [closing ? "Quem removeu" : into ? "Quem guardou" : "Quem tirou", one.person],
    ...(detail ? [[`Registrado ${recorded?.person ? by(recorded) : "em"}`, dayAndHour(detail.recorded_at)]] : []),
  ];
  return (
    <div class="details">
      <dl>
        {rows.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {history.length > 0 && (
        <ol class="history" aria-label="Histórico">
          {history.map((one) => (
            <HistoryItem key={one.revision} one={one} />
          ))}
        </ol>
      )}
      {error && <p class="error">{error}</p>}
      {fixed ? (
        <div class="actions">
          <p class="note">Esta meta foi removida. Não dá mais para mudar o que está aqui.</p>
        </div>
      ) : (
        <Excluding
          excluded={one.excluded}
          until={detail?.restorable_until}
          ask={(busy, act, onStay) => (
            <Asking
              {...{ busy, into, onStay }}
              onExclude={() =>
                act(async () => {
                  const now = await excludeSaving(number, { revision });
                  onExclude?.(now);
                })
              }
            />
          )}
          onRestore={() => restoreSaving(number)}
          isGone={(problem) => !!savingNow(problem)?.excluded}
        >
          <button type="button" onClick={() => onSaving({ number })}>
            Editar
          </button>
        </Excluding>
      )}
    </div>
  );
}

interface AskingProps {
  busy: boolean;
  into: boolean;
  onExclude: () => void;
  onStay: () => void;
}

function Asking({ busy, into, onExclude, onStay }: AskingProps) {
  const stay = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => stay.current?.focus(), []);
  const title = into ? "Excluir o que foi guardado?" : "Excluir o que foi tirado?";
  return (
    <div
      class="leaving"
      role="alertdialog"
      aria-label={title}
      aria-describedby={id}
      onKeyDown={(event) => event.key === "Escape" && onStay()}
    >
      <strong>{title}</strong>
      <p id={id}>
        {into
          ? "O dinheiro sai da meta e volta a ficar livre no mês em que foi guardado."
          : "O dinheiro volta para a meta e deixa de estar livre no mês em que foi tirado."}{" "}
        Dá para desfazer por 30 dias.
      </p>
      <div>
        <button type="button" class="main" ref={stay} onClick={onStay}>
          Manter
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={onExclude}>
          Excluir
        </button>
      </div>
    </div>
  );
}

// --- what the forms share ---------------------------------------------------------------------------------------------

/** Is it the same, written another way? "50" and "50,00" are. */
function same(name: string, one: string, other: string): boolean {
  const plain = (text: string) =>
    name === "amount"
      ? Number(text.replace(/^R\$/i, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."))
      : text.trim();
  return plain(one) === plain(other);
}

interface Wrong {
  field?: string;
  error: string;
}

/** What the person typed, over how it is now (`is`) and how it was when the form opened (`was`). */
function useTyped<N extends string>(is: Record<N, string>, was: Record<N, string>, before: Partial<Record<N, string>> = {}) {
  type Values = Record<N, string>;
  const [typed, setTyped] = useState<Partial<Values>>(before);
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person did not want
  const [wrong, setWrong] = useState<Wrong>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const value = { ...is, ...typed } as Values;
  const changed = (Object.keys(is) as N[]).filter((name) => !same(name, value[name], is[name]));
  /** Typed here, and changed by someone else to something else. */
  const disputed = changed.filter((name) => is[name] !== was[name] && kept[name] !== is[name]);
  const editing = changed.length > 0;
  useEffect(() => {
    inTheMiddle("meta", editing);
    return () => inTheMiddle("meta", false);
  }, [editing]);
  useLayoutEffect(() => {
    if (wrong?.field) form.current!.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
  }, [wrong]);
  return {
    ...{ value, changed, disputed, wrong, setWrong, busy, setBusy, form },
    type: (name: N) => (text: string) => {
      setTyped((had) => ({ ...had, [name]: text }));
      setWrong((had) => (had?.field === name ? undefined : had));
    },
    errorOf: (name: N) => (wrong?.field === name ? wrong.error : undefined),
    /** Nothing is saved before the person says what stays in each of the disputed ones. */
    settled(): boolean {
      if (!disputed.length) return true;
      setWrong({ error: CHOOSE_FIRST });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return false;
    },
    theirs(name: N, label: string, said: string) {
      if (!disputed.includes(name)) return null;
      return (
        <div class="theirs">
          <p>Mudou para {said}</p>
          <button
            type="button"
            aria-label={`Usar ${said}: ${label}`}
            onClick={() => setTyped(({ [name]: _, ...rest }) => rest as Partial<Values>)}
          >
            Usar
          </button>
          <button
            type="button"
            aria-label={`Manter o meu: ${label}`}
            onClick={() => setKept((had) => ({ ...had, [name]: is[name] }))}
          >
            Manter o meu
          </button>
        </div>
      );
    },
  };
}

interface WhenFieldProps {
  type: "date" | "time";
  label: string;
  value: string;
  onValue: (value: string) => void;
  error?: string;
  hint?: string;
  children?: ComponentChildren;
}

function WhenField({ type, label, value, onValue, error, hint, children }: WhenFieldProps) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      <input
        id={id}
        type={type as "date"} // Preact's types want one input per type
        value={value}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        onInput={(event) => onValue(event.currentTarget.value)}
      />
      {error ? (
        <p id={`${id}-note`} class="error" role="alert">
          {error}
        </p>
      ) : (
        hint && (
          <p id={`${id}-note`} class="note">
            {hint}
          </p>
        )
      )}
      {children}
    </div>
  );
}

interface AmountFieldProps {
  label: string;
  value: string;
  onValue: (value: string) => void;
  error?: string;
  hint?: string;
  plan?: boolean; // it is no money yet
  children?: ComponentChildren;
}

function AmountField({ plan = false, children, ...given }: AmountFieldProps) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <div class="field">
      <Field
        {...given}
        input={input}
        look="amount-field"
        inputMode="decimal"
        placeholder="0,00"
        autocomplete="off"
      />
      {children}
    </div>
  );
}

const NO_AMOUNT = "Escreva o valor assim: 1.234,56.";

interface FrameProps {
  dialog: RefObject<HTMLDialogElement | null>;
  heading: RefObject<HTMLHeadingElement | null>;
  title: string;
  onClose: () => void;
  children: ComponentChildren;
}

function Frame({ dialog, heading, title, onClose, children }: FrameProps) {
  const id = useId();
  useLayoutEffect(() => dialog.current!.showModal(), []);
  useLayoutEffect(() => heading.current!.focus(), []); // not a field, as in edit.tsx
  return (
    <dialog ref={dialog} class="edit" aria-labelledby={id} onClose={onClose}>
      <h2 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {children}
    </dialog>
  );
}

/** Until there is something to fill in: what went wrong, and what can be done about it. */
function Loading({ problem, onRetry, onClose }: { problem: unknown; onRetry: () => void; onClose: () => void }) {
  return (
    <>
      {problem ? (
        <p class="error" role="alert">
          {why(problem)}
        </p>
      ) : (
        <p class="note">Carregando…</p>
      )}
      <div class="buttons">
        {!!problem && (
          <button type="button" class="main" onClick={onRetry}>
            Tentar de novo
          </button>
        )}
        <button type="button" onClick={onClose}>
          Cancelar
        </button>
      </div>
    </>
  );
}

const Gone = ({ onClose }: { onClose: () => void }) => (
  <>
    <p role="alert">Esta meta não está mais na lista.</p>
    <div class="buttons">
      <button type="button" class="main" onClick={onClose}>
        Fechar
      </button>
    </div>
  </>
);

/** The metas, for as long as a form about them is open. -> as they are, and as they were when it opened. */
function useMetas(panel: Panel) {
  const [begun, setBegun] = useState<Metas>();
  const { seen, behind } = panel.metas;
  useLayoutEffect(() => {
    panel.metas.want("all");
    return () => panel.metas.want(null);
  }, []);
  useEffect(() => {
    if (!begun && seen && !behind) setBegun(seen);
  });
  return { begun, seen };
}

// --- the form of a meta -------------------------------------------------------------------------------------------------

interface DialogProps {
  panel: Panel;
  which: number | "new";
  onClose: (gone: boolean) => void; // `gone`: with its meta, what it was opened from goes too
}

export function MetaDialog({ panel, which, onClose }: DialogProps) {
  const [removing, setRemoving] = useState<MetaShown>(); // as it was when the person was asked
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const removed = useRef(false);
  const { begun, seen } = useMetas(panel);
  const asking = removing !== undefined;
  useEffect(() => heading.current!.focus(), [asking]);

  const find = (list: Metas) => list.metas.find((one) => one.id === which);
  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Metas, said: string) => {
    removed.current = which !== "new" && !find(now);
    panel.tellOfMeta(said);
    close();
    panel.metas.take(now);
  };
  const learn = (latest: MetaShown) =>
    panel.metas.take({ ...seen!, metas: seen!.metas.map((one) => (one.id === latest.id ? latest : one)) });
  const now = seen ? find(seen) : undefined;
  const gone = !!begun && which !== "new" && !now;
  if (gone) removed.current = true;
  let title = which === "new" ? "Nova meta" : "Editar meta";
  if (removing && now) title = `Remover a meta ${now.name}?`;
  return (
    <Frame {...{ dialog, heading, title }} onClose={() => onClose(removed.current)}>
      {!begun || !seen ? (
        <Loading problem={panel.metas.problem} onRetry={panel.metas.retry} onClose={close} />
      ) : gone ? (
        <Gone onClose={close} />
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={asking}>
            <MetaForm base={now} begun={find(begun)} today={seen.today} onLearn={learn} onDone={finish} onCancel={close}>
              {now && (
                <div class="actions">
                  <button type="button" class="danger" onClick={() => setRemoving(now)}>
                    Remover
                  </button>
                </div>
              )}
            </MetaForm>
          </div>
          {removing && (
            <Removing
              one={removing}
              today={seen.today}
              onLearn={(latest) => {
                learn(latest);
                setRemoving(latest);
              }}
              onDone={finish}
              onBack={() => setRemoving(undefined)}
            />
          )}
        </>
      )}
    </Frame>
  );
}

interface FormProps {
  base?: MetaShown; // as it is now; undefined: a new one
  begun?: MetaShown; // as it was when the form opened
  today: string;
  onLearn: (one: MetaShown) => void;
  onDone: (now: Metas, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

const values = (one?: MetaShown) => ({ amount: one?.amount ?? "", name: one?.name ?? "", until: one?.until ?? "" });
const AMOUNT = "Valor da meta em reais";
const UNTIL = "Para quando (opcional)";

function MetaForm({ base, begun, today, onLearn, onDone, onCancel, children }: FormProps) {
  const is = values(base);
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped(is, values(begun));
  const input = useRef<HTMLInputElement>(null);

  async function save(event: Event) {
    event.preventDefault();
    if (busy || !settled()) return;
    if (base && !changed.length) return onCancel();
    if (!value.amount.trim()) return setWrong({ field: "amount", error: NO_AMOUNT });
    if (!value.name.trim()) return setWrong({ field: "name", error: "Dê um nome para a meta." });
    const all = { amount: value.amount, name: value.name, until: value.until || null };
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
        onDone(await changeMeta(base.id, { revision: base.revision, ...sent }), "Meta salva.");
      } else onDone(await addMeta(all), "Meta criada.");
    } catch (problem) {
      const latest = metaNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      const field = unfit(problem);
      setWrong({ field: field === "date" ? "until" : field, error: why(problem) });
    }
  }

  // Money that went in or out changes it too, and nothing of what is in this form.
  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && base && begun && Object.keys(is).some((name) => is[name as "name"] !== values(begun)[name as "name"]);
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {changedMeanwhile(base.changed_by, "esta meta")}
        </p>
      )}
      <AmountField plan label={AMOUNT} value={value.amount} onValue={type("amount")} error={errorOf("amount")}>
        {theirs("amount", AMOUNT, `R$ ${is.amount}`)}
      </AmountField>
      <div class="field">
        <Field
          label="Nome"
          hint="Como vocês chamam a meta na conversa."
          value={value.name}
          onValue={type("name")}
          input={input}
          maxLength={40}
          error={errorOf("name")}
          autocomplete="off"
        />
        {theirs("name", "Nome", is.name)}
      </div>
      <WhenField
        type="date"
        label={UNTIL}
        value={value.until}
        onValue={type("until")}
        error={errorOf("until")}
        hint="Com um dia marcado, o Painel mostra quanto guardar por mês."
      >
        {theirs("until", UNTIL, is.until ? dayName(is.until, today) : "sem data")}
      </WhenField>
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

interface RemovingProps {
  one: MetaShown;
  today: string;
  onLearn: (one: MetaShown) => void;
  onDone: (now: Metas, said: string) => void;
  onBack: () => void;
}

/** What happens to the money is said before, and it is what the person agrees to: if the amount changes
 * meanwhile, they are asked again. */
function Removing({ one, today, onLearn, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { id, revision, name, saved } = one;
  const empty = saved === "0,00";
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const freed = empty ? "" : ` R$ ${saved} voltaram a ficar livres.`;
      onDone(await removeMeta(id, { revision, saved }), `Você removeu a meta ${name}.${freed}`);
    } catch (problem) {
      const latest = metaNow(problem);
      if (latest) onLearn(latest);
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>
        {empty
          ? "Não tem dinheiro guardado nela."
          : inOnePiece(`Os R$ ${saved} guardados nela voltam a ficar livres em ${monthName(today)}.`)}{" "}
        Não dá para desfazer.
      </p>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="buttons">
        <button type="button" onClick={onBack}>
          Voltar
        </button>
        <button type="button" class="danger" aria-disabled={busy} onClick={remove}>
          Remover
        </button>
      </div>
    </div>
  );
}

// --- the form of the money --------------------------------------------------------------------------------------------------

interface Moved {
  amount: string;
  meta: string;
  date: string;
  time: string;
}

interface SavingDialogProps {
  panel: Panel;
  what: Moving;
  revision: number; // the one the page last heard of: when it changes, the form looks again
  /** What was sent before had been recorded, and is not what is typed now. */
  onAlready: (what: Moving) => void;
  onClose: () => void;
}

export function SavingDialog({ panel, what: asked, revision, onAlready, onClose }: SavingDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { begun, seen } = useMetas(panel);
  const [base, setBase] = useState<SavingDetail>();
  const [first, setFirst] = useState<SavingDetail>(); // as it was when the form opened
  const [problem, setProblem] = useState<unknown>();
  const number = "number" in asked ? asked.number : null;

  const learn = (now: SavingDetail) => {
    setBase((had) => (had && had.revision > now.revision ? had : now));
    setFirst((had) => had ?? now);
  };
  const load = () => {
    if (number === null) return;
    setProblem(undefined);
    savingDetail(number).then(learn, setProblem);
  };
  useEffect(load, []);
  useEffect(() => {
    if (base && revision > base.revision) savingDetail(base.number).then(learn, () => {}); // saving it says what is wrong
  }, [revision]);

  const close = () => dialog.current!.close();
  const retry = () => {
    if (panel.metas.problem) panel.metas.retry();
    load();
  };
  const meta = "meta" in asked ? seen?.metas.find(({ id }) => id === asked.meta) : undefined;
  const into = ("what" in asked ? asked.what : base?.what) !== "out";
  let title = "";
  if (number !== null) title = base ? (into ? "Editar o que foi guardado" : "Editar o que foi tirado") : "Editar";
  else title = `${into ? "Guardar" : "Tirar"}${meta ? ` ${into ? "na" : "da"} meta ${meta.name}` : ""}`;
  const ready = begun && seen && (number === null || (base && first));
  return (
    <Frame {...{ dialog, heading, title, onClose }}>
      {!ready ? (
        <Loading problem={problem ?? panel.metas.problem} onRetry={retry} onClose={close} />
      ) : base && first ? (
        <CorrectForm
          {...{ base, first }}
          metas={seen.metas}
          before={"number" in asked ? asked.typed : undefined}
          onLearn={learn}
          onDone={close}
        />
      ) : meta ? (
        <MoveForm
          {...{ meta, into }}
          today={seen.today}
          onDone={(done) => {
            panel.tellOfMeta(`R$ ${done.amount} ${into ? "guardados na" : "tirados da"} meta ${done.name}.`);
            close();
          }}
          onAlready={(what) => {
            close();
            onAlready(what);
          }}
          onCancel={close}
        />
      ) : (
        <Gone onClose={close} />
      )}
    </Frame>
  );
}

interface MoveFormProps {
  meta: MetaShown;
  into: boolean;
  today: string;
  onDone: (one: SavingDetail) => void;
  onAlready: (what: Moving) => void;
  onCancel: () => void;
}

/** Money that goes in, or comes out: of today and of now, unless the person says when it was. */
function MoveForm({ meta, into, today, onDone, onAlready, onCancel }: MoveFormProps) {
  const [key] = useState(() => crypto.randomUUID()); // sent twice with the same one, it counts once
  const [start] = useState(() => ({ amount: "", date: today, time: hourOf(really(Date.now())) }));
  const { value, wrong, setWrong, busy, setBusy, form, type, errorOf } = useTyped(start, start);
  const [alike, setAlike] = useState<SavingShown[]>([]);
  const seen = useRef<number[]>([]); // the ones the person said it is not
  // The hour of now is no hour of another day.
  const [said, setSaid] = useState(false);
  const time = said || value.date === start.date ? value.time : "";
  const typing = (name: "amount" | "date" | "time") => (text: string) => {
    if (name === "time") setSaid(true);
    setAlike([]); // what is in the form is not what the person was asked about any more
    type(name)(text);
  };

  async function send() {
    if (busy) return;
    if (!value.amount.trim()) return setWrong({ field: "amount", error: NO_AMOUNT });
    setBusy(true);
    setWrong(undefined);
    const typed = { amount: value.amount, date: value.date, time };
    try {
      const done = await addSaving(meta.id, { key, what: into ? "in" : "out", ...typed, seen: seen.current });
      const is = moved(done);
      const other = (["amount", "date", "time"] as const).some((name) => !same(name, typed[name], is[name]));
      if (other) onAlready({ number: done.number, typed });
      else onDone(done);
    } catch (problem) {
      setBusy(false);
      const found = savingsAlike(problem);
      if (found) return setAlike(found);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }
  const anyway = () => {
    seen.current = [...seen.current, ...alike.map(({ number }) => number)];
    setAlike([]);
    void send();
  };

  const verb = into ? "Guardar" : "Tirar";
  return (
    <form
      ref={form}
      method="post"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <AmountField
        label="Valor em reais"
        value={value.amount}
        onValue={typing("amount")}
        error={errorOf("amount")}
        hint={into ? undefined : `Esta meta tem R$\u00a0${meta.saved}.`}
      />
      <div class="when-it-was">
        <WhenField type="date" label="Data" value={value.date} onValue={typing("date")} error={errorOf("date")} />
        <WhenField type="time" label="Hora (opcional)" value={time} onValue={typing("time")} error={errorOf("time")} />
      </div>
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      {alike.length > 0 && <AlikeOnes {...{ alike, busy }} onAnyway={anyway} onNone={onCancel} />}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy}>
          {busy ? "Salvando…" : verb}
        </button>
        <button type="button" onClick={onCancel}>
          Cancelar
        </button>
      </div>
    </form>
  );
}

interface AlikeProps {
  alike: SavingShown[];
  busy: boolean;
  onAnyway: () => void;
  onNone: () => void;
}

/** It may have been told already: the person says. */
function AlikeOnes({ alike, busy, onAnyway, onNone }: AlikeProps) {
  const box = useAttention();
  return (
    <div class="meanwhile alike" role="alert" tabIndex={-1} ref={box}>
      <p>Parece que isso já está registrado:</p>
      <ul>
        {alike.map(({ number, what, amount, name, date, person }) => (
          <li key={number}>
            <b>
              R$ {amount} {what === "in" ? "na" : "da"} meta {name}
            </b>
            <br />
            {fullDay(date)}, {person}
          </li>
        ))}
      </ul>
      <button type="button" aria-disabled={busy} onClick={onAnyway}>
        É outro, registrar também
      </button>
      <button type="button" onClick={onNone}>
        É o mesmo, não registrar
      </button>
    </div>
  );
}

const moved = (one: SavingDetail): Moved => ({
  amount: one.amount,
  meta: String(one.meta),
  date: one.date,
  time: one.time ?? "",
});

interface CorrectFormProps {
  base: SavingDetail;
  first: SavingDetail;
  metas: MetaShown[];
  before?: Partial<Moved>;
  onLearn: (now: SavingDetail) => void;
  onDone: () => void;
}

function CorrectForm({ base, first, metas, before, onLearn, onDone }: CorrectFormProps) {
  const is = moved(base);
  const { value, changed, wrong, setWrong, busy, setBusy, form, type, errorOf, settled, theirs } = useTyped(is, moved(first), before);
  const id = useId();
  const over = base.excluded || base.fixed;

  async function save(event: Event) {
    event.preventDefault();
    if (busy || over || !settled()) return;
    if (!changed.length) return onDone();
    if (!value.amount.trim()) return setWrong({ field: "amount", error: NO_AMOUNT });
    setBusy(true);
    setWrong(undefined);
    try {
      const all = { ...value, meta: Number(value.meta) };
      const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
      await correctSaving(base.number, { revision: base.revision, ...sent });
      onDone();
    } catch (problem) {
      const latest = savingNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  const changer = base.history.at(-1)?.person ?? "Alguém";
  const nameOf = (id: string) => metas.find((one) => String(one.id) === id)?.name ?? base.name;
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {before && (
        <p class="meanwhile" role="status">
          Isso já estava registrado com o que você escreveu antes. Confira e salve o que mudou.
        </p>
      )}
      {!busy && base.revision !== first.revision && (
        <p class="meanwhile" role="alert">
          {base.excluded
            ? `${changer} excluiu isso enquanto você editava. Para mudar, desfaça antes a exclusão.`
            : changedMeanwhile(changer, "isso")}
        </p>
      )}
      <AmountField label="Valor em reais" value={value.amount} onValue={type("amount")} error={errorOf("amount")}>
        {theirs("amount", "Valor em reais", `R$ ${is.amount}`)}
      </AmountField>
      {metas.length > 1 && (
        <div class="field" role="group" aria-labelledby={id}>
          <span class="label" id={id}>
            Meta
          </span>
          <Chips value={value.meta} options={metas.map(({ id, name }) => [String(id), name] as const)} onChoose={type("meta")} />
          {theirs("meta", "Meta", nameOf(is.meta))}
        </div>
      )}
      <div class="when-it-was">
        <WhenField type="date" label="Data" value={value.date} onValue={type("date")} error={errorOf("date")}>
          {theirs("date", "Data", fullDay(is.date))}
        </WhenField>
        <WhenField type="time" label="Hora (opcional)" value={value.time} onValue={type("time")} error={errorOf("time")}>
          {theirs("time", "Hora", is.time || "sem hora")}
        </WhenField>
      </div>
      {wrong && !wrong.field && (
        <p class="error" role="alert">
          {wrong.error}
        </p>
      )}
      <div class="buttons">
        <button type="submit" class="main" aria-disabled={busy || over}>
          {busy ? "Salvando…" : "Salvar"}
        </button>
        <button type="button" onClick={onDone}>
          Cancelar
        </button>
      </div>
    </form>
  );
}
