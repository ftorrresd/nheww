// The credit cards in the Painel: the faturas of each, the page of one fatura, the form of a cartão, and
// what the form of a lançamento asks about them. On which fatura something is, and what it comes to, is
// worked out by the program (cartoes.py).
//
// The form is as the one of a cota (cotas.tsx): it holds the cartão as it is now and, apart from it, only
// what the person typed.
import type { ComponentChildren } from "preact";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "preact/hooks";
import { addCartao, cartaoNow, changeCartao, fatura, removeCartao, unfit } from "./api";
import type {
  Behind,
  Cartoes,
  CartaoShown,
  Choices,
  Entry,
  EntryDetail,
  FaturaBehind,
  FaturaShown,
  Painel,
} from "./api-types";
import { why } from "./categories";
import type { Editable } from "./entry";
import { Field } from "./field";
import { inOnePiece } from "./links";
import { cameBack, type Panel, positive } from "./painel";
import { howMany, Lines, Problem } from "./painel-page";
import { dayName, monthName } from "./periods";
import { swap } from "./place";
import { placeOf } from "./search";
import { inTheMiddle } from "./update";

// --- the address of a fatura -----------------------------------------------------------------------------

/** What the address says in place of a period: a fatura is of no month. */
const FATURA = "fatura";
const nameOf = (cartao: number, month: string) => `${cartao}-${month}`;
export const faturaPlace = (cartao: number, month: string) => `#/painel/${FATURA}/${nameOf(cartao, month)}`;
/** Of an address, or of what the list is asked for. */
export const inFatura = (place: string) => place.replace("#/painel/", "").startsWith(`${FATURA}/`);

/** A fatura as a list of lançamentos, which is what its page shows. */
export type FaturaList = Behind & { fatura: FaturaBehind };

export async function faturaAt(name: string): Promise<FaturaList> {
  const [cartao = "", ...month] = name.split("-");
  const found = await fatura(cartao, month.join("-"));
  const { ledger, today, entries, cartao: named } = found;
  return {
    ...{ ledger, today, entries, name: named, fatura: found },
    ...{ period: null, of: FATURA, amount: found.fatura.total, totals: null, pending: [],
    previstos: [], count: entries.length },
  };
}

// --- in words ----------------------------------------------------------------------------------------------

const isPaid = ({ state, paid, left }: FaturaShown) => state === "closed" && paid !== null && left === "0,00";

function titleOf(one: FaturaShown): string {
  if (isPaid(one)) return "Fatura paga";
  return { closed: "Fatura fechada", open: "Fatura aberta", coming: "Próxima fatura" }[one.state];
}

function due({ due: day }: FaturaShown, today: string): string {
  if (day === today) return "vence hoje";
  return `${day < today ? "venceu" : "vence"} em ${dayName(day, today)}`;
}

const short = (day: string) => day.split("-").reverse().slice(0, 2).join("/");

/** "Fecha em 10/01 e vence em 17/01": the year goes without saying, of the faturas around now. */
function inShort(one: FaturaShown, today: string): string {
  const { closes, due: day, state } = one;
  const last = day === today ? "vence hoje" : `${day < today ? "venceu" : "vence"} em ${short(day)}`;
  return `${state === "closed" ? "Fechou" : "Fecha"} em ${short(closes)} e ${last}`;
}

/** "Fecha em 10 de janeiro e vence em 17 de janeiro" */
function daysOf(one: FaturaShown, today: string): string {
  const closes = `${one.state === "closed" ? "Fechou" : "Fecha"} em ${dayName(one.closes, today)}`;
  return `${closes} e ${due(one, today)}`;
}

/** What was paid of it, when somebody said so. */
function paidOf(one: FaturaShown): string {
  if (one.paid === null || isPaid(one)) return "";
  return `Já foram pagos R$ ${one.paid}. Faltam R$ ${one.left}.`;
}

/** What it comes to; when more came back in estornos than was bought, the bank owes it. */
const Total = ({ amount }: { amount: string }) => (
  <>
    {cameBack(amount) && "crédito de "}
    <span class="hidden">R$ </span>
    {positive(amount)}
  </>
);

// --- in the Painel -----------------------------------------------------------------------------------------

interface CartaoListProps {
  panel: Panel;
  seen: Painel;
  onEdit: (which: number | "new") => void;
}

/** The part of the Painel with the faturas of now. A month that is not this one does not have it. */
export function CartaoList({ panel, seen, onEdit }: CartaoListProps) {
  const { cartoes, loose, today } = seen;
  const id = useId();
  if (!cartoes) return null;
  const edit = (which: number | "new") => {
    panel.tellOfCartao("");
    onEdit(which);
  };
  return (
    <section class="cartoes" aria-labelledby={id}>
      <div class="head">
        <h2 id={id}>Cartões</h2>
        <button type="button" class="link" onClick={() => edit("new")}>
          Novo cartão
        </button>
      </div>
      <p class="done" role="status">
        {panel.cartaoSaid}
      </p>
      {cartoes.length === 0 ? (
        <p class="note">
          Cadastre um cartão de crédito com o dia em que a fatura fecha e o dia em que ela vence. O nheww mostra
          quanto já tem em cada fatura e avisa na véspera do vencimento.
        </p>
      ) : (
        <>
          <p class="note">
            Cada fatura vai de um fechamento ao outro, e não do começo ao fim do mês. Por isso o total dela é
            diferente do que saiu em {monthName(today)}.
          </p>
          {cartoes.map((one) => (
            <div key={one.id} class="cartao" role="group" aria-label={one.name}>
              <div class="head">
                <h3>{one.name}</h3>
                <button type="button" class="link" aria-label={`Editar o cartão ${one.name}`} onClick={() => edit(one.id)}>
                  Editar
                </button>
              </div>
              <ul aria-label={`Faturas do cartão ${one.name}`}>
                {one.faturas.map((each) => (
                  <li key={each.month}>
                    <FaturaLink cartao={one.id} one={each} today={today} />
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {loose > 0 && (
            <p class="note loose">
              {loose === 1
                ? "1 compra no crédito está sem cartão e não aparece em nenhuma fatura."
                : `${loose.toLocaleString("pt-BR")} compras no crédito estão sem cartão e não aparecem em nenhuma fatura.`}{" "}
              <a class="link" href={placeOf({ method: "credit_card" })}>
                Ver compras no crédito
              </a>
            </p>
          )}
        </>
      )}
    </section>
  );
}

/** Pale while there is something to pay, as all that is not settled yet, and filled once it is paid. */
function FaturaLink({ cartao, one, today }: { cartao: number; one: FaturaShown; today: string }) {
  const { month, total, entries } = one;
  return (
    <a
      class={`fatura is-entry${isPaid(one) ? "" : " is-pale"}`}
      href={faturaPlace(cartao, month)}
      data-of={nameOf(cartao, month)}
    >
      <span class="which">{titleOf(one)}</span>{" "}
      <b class="amount">
        <Total amount={total} />
      </b>{" "}
      <span class="about">
        {inShort(one, today)}. {entries ? `${howMany(entries, "lançamento").replace(" ", "\u00a0")}.` : "Sem\u00a0lançamentos."}{" "}
        {inOnePiece(paidOf(one))}
      </span>
    </a>
  );
}

// --- one fatura --------------------------------------------------------------------------------------------

export function FaturaPage({ panel, onEdit }: { panel: Panel; onEdit: (what: Editable) => void }) {
  const { list } = panel;
  const seen = panel.listed;
  if (!seen || !("fatura" in seen)) {
    return (
      <>
        <h1 tabIndex={-1}>Fatura</h1>
        {list.problem ? <Problem of={list} /> : <p class="note">Carregando…</p>}
      </>
    );
  }
  const { today } = seen;
  const { cartao, fatura: one, earlier, later } = seen.fatura;
  const [id] = list.answers!.split("/")[1]!.split("-");
  const paid = paidOf(one);
  const beside = (month: string, label: string, drawing: string) => (
    <button type="button" class="icon" aria-label={label} title={label} onClick={() => swap(faturaPlace(Number(id), month))}>
      <svg aria-hidden="true" viewBox="0 0 18 18" width="20" height="20">
        <path d={drawing} />
      </svg>
    </button>
  );
  return (
    <>
      <div class="head">
        <h1 tabIndex={-1}>
          {cartao}
          <span class="hidden">: fatura que {due(one, today)}</span>
        </h1>
        <div class="around">
          {beside(earlier, "Fatura anterior", "M11.5 3.5L6 9l5.5 5.5")}
          {beside(later, "Fatura seguinte", "M6.5 3.5L12 9l-5.5 5.5")}
        </div>
      </div>
      <p class="total">
        <Total amount={one.total} />
      </p>
      <p class="note">
        {(one.state === "open" || isPaid(one)) && `${titleOf(one)}. `}
        {daysOf(one, today)}. {inOnePiece(paid)}
      </p>
      <p class="note">
        Entram as compras de {dayName(one.first, today)} a {dayName(one.last, today)}, e não as de um mês do
        calendário.
      </p>
      {panel.chat.connected && <Problem of={list} />}
      {seen.count === 0 && <p class="nothing">Nenhum lançamento nesta fatura.</p>}
      <Lines {...{ panel, seen, onEdit }} />
    </>
  );
}

// --- in the form of a lançamento -----------------------------------------------------------------------------

/** The choice of a cartão that is not registered. */
export const OTHER = "0";

/** Is a cartão asked for? Of what was spent by credit card, and of a transfer, which may pay a fatura. */
export const onCartao = (kind: Entry["kind"], method: string) =>
  kind === "transfer" || (kind !== "income" && method === "credit_card");

/** The ones there are, and the one it has even if that was removed. */
export function cartaoChoices(cartoes: Choices["cartoes"], { cartao, cartao_id }: EntryDetail) {
  const all = cartoes.map(({ id, name }) => [String(id), name] as const);
  if (cartao === null || cartoes.some(({ id }) => id === cartao_id)) return all;
  return [[String(cartao_id), cartao] as const, ...all];
}

export const sentCartao = (value: string) => (value === "" || value === OTHER ? null : Number(value));

// --- the form of a cartão ------------------------------------------------------------------------------------

interface DialogProps {
  panel: Panel;
  which: number | "new";
  onClose: (gone: boolean) => void; // `gone`: with its cartão, what it was opened from goes too
}

export function CartaoDialog({ panel, which, onClose }: DialogProps) {
  const [removing, setRemoving] = useState(false);
  const [begun, setBegun] = useState<Cartoes>();
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const removed = useRef(false);
  const id = useId();
  const { seen, behind, problem } = panel.cartoes;
  useLayoutEffect(() => {
    dialog.current!.showModal();
    panel.cartoes.want("all");
    return () => panel.cartoes.want(null);
  }, []);
  useLayoutEffect(() => heading.current!.focus(), [removing]); // not a field, as in edit.tsx
  useEffect(() => {
    if (!begun && seen && !behind) setBegun(seen);
  });

  const find = (list: Cartoes) => list.cartoes.find((one) => one.id === which);
  const close = () => dialog.current!.close(); // the focus goes back to where it was
  const finish = (now: Cartoes, said: string) => {
    removed.current = which !== "new" && !find(now);
    panel.tellOfCartao(said);
    close();
    panel.cartoes.take(now);
  };
  const now = seen && find(seen);
  const gone = !!begun && which !== "new" && !now;
  if (gone) removed.current = true;
  let title = which === "new" ? "Novo cartão" : "Editar cartão";
  if (removing && now) title = `Remover o cartão ${now.name}?`;
  return (
    <dialog ref={dialog} class="edit" aria-labelledby={id} onClose={() => onClose(removed.current)}>
      <h2 id={id} ref={heading} tabIndex={-1}>
        {title}
      </h2>
      {!begun || !seen ? (
        <>
          {problem ? (
            <p class="error" role="alert">
              {why(problem)}
            </p>
          ) : (
            <p class="note">Carregando…</p>
          )}
          <div class="buttons">
            {problem && (
              <button type="button" class="main" onClick={panel.cartoes.retry}>
                Tentar de novo
              </button>
            )}
            <button type="button" onClick={close}>
              Cancelar
            </button>
          </div>
        </>
      ) : gone ? (
        <>
          <p role="alert">Este cartão não está mais na lista.</p>
          <div class="buttons">
            <button type="button" class="main" onClick={close}>
              Fechar
            </button>
          </div>
        </>
      ) : (
        <>
          {/* It stays, with what was typed, while the person is asked about removing. */}
          <div hidden={removing}>
            <CartaoForm
              list={seen}
              base={now || undefined}
              begun={find(begun)}
              onLearn={(latest) =>
                panel.cartoes.take({
                  ...seen,
                  cartoes: seen.cartoes.map((one) =>
                    one.id === latest.id && one.revision < latest.revision ? latest : one,
                  ),
                })
              }
              onDone={finish}
              onCancel={close}
            >
              {now && (
                <div class="actions">
                  <button type="button" class="danger" onClick={() => setRemoving(true)}>
                    Remover
                  </button>
                </div>
              )}
            </CartaoForm>
          </div>
          {removing && now && <Removing one={now} onDone={finish} onBack={() => setRemoving(false)} />}
        </>
      )}
    </dialog>
  );
}

type Name = "name" | "closes" | "due";
type Values = Record<Name, string>;
const NAMES: Name[] = ["name", "closes", "due"];
const LABELS: Values = {
  name: "Nome",
  closes: "Dia em que a fatura fecha",
  due: "Dia em que a fatura vence",
};
const values = (one?: CartaoShown): Values => ({
  name: one?.name ?? "",
  closes: String(one?.closes ?? ""),
  due: String(one?.due ?? ""),
});

interface FormProps {
  list: Cartoes;
  base?: CartaoShown; // as it is now; undefined: a new one
  begun?: CartaoShown; // as it was when the form opened
  onLearn: (one: CartaoShown) => void;
  onDone: (now: Cartoes, said: string) => void;
  onCancel: () => void;
  children: ComponentChildren;
}

function CartaoForm({ list, base, begun, onLearn, onDone, onCancel, children }: FormProps) {
  const [typed, setTyped] = useState<Partial<Values>>({});
  const [kept, setKept] = useState<Partial<Values>>({}); // what it became, and the person did not want
  const [take, setTake] = useState(list.cartoes.length === 0);
  const [wrong, setWrong] = useState<{ field?: string; error: string }>();
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const [is, was] = [values(base), values(begun)];
  const value = { ...is, ...typed };
  const changed = NAMES.filter((name) => value[name].trim() !== is[name]);
  /** Typed here, and changed by someone else to something else. */
  const disputed = changed.filter((name) => base && is[name] !== was[name] && kept[name] !== is[name]);
  const editing = changed.length > 0;
  useEffect(() => {
    inTheMiddle("cartao", editing);
    return () => inTheMiddle("cartao", false);
  }, [editing]);
  useLayoutEffect(() => {
    if (wrong?.field) form.current!.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
  }, [wrong]);

  const type = (name: Name) => (text: string) => {
    setTyped((had) => ({ ...had, [name]: text }));
    if (wrong?.field === name) setWrong(undefined);
  };
  const errorOf = (name: Name) => (wrong?.field === name ? wrong.error : undefined);

  async function save(event: Event) {
    event.preventDefault();
    if (busy) return;
    if (disputed.length) {
      setWrong({ error: "Escolha antes o que fica em cada campo que também mudou." });
      form.current!.querySelector<HTMLElement>(".theirs button")?.focus();
      return;
    }
    if (base && !changed.length) return onCancel();
    const missing = NAMES.find((name) => !value[name].trim());
    if (missing) {
      setWrong({ field: missing, error: missing === "name" ? "Dê um nome para o cartão." : "Escolha o dia." });
      return;
    }
    const all = { name: value.name, closes: Number(value.closes), due: Number(value.due) };
    setBusy(true);
    setWrong(undefined);
    try {
      if (base) {
        const sent = Object.fromEntries(changed.map((name) => [name, all[name]]));
        onDone(await changeCartao(base.id, { revision: base.revision, ...sent }), "Cartão salvo.");
      } else onDone(await addCartao({ ...all, take: take && list.loose > 0 }), "Cartão cadastrado.");
    } catch (problem) {
      const latest = cartaoNow(problem);
      setBusy(false);
      if (latest) return onLearn(latest);
      setWrong({ field: unfit(problem), error: why(problem) });
    }
  }

  const theirs = (name: Name) => {
    if (!disputed.includes(name)) return null;
    const said = name === "name" ? is.name : `dia ${is[name]}`;
    return (
      <div class="theirs">
        <p>Mudou para {said}</p>
        <button
          type="button"
          onClick={() => setTyped(({ [name]: _, ...rest }) => rest)}
          aria-label={`Usar ${said}: ${LABELS[name]}`}
        >
          Usar
        </button>
        <button
          type="button"
          onClick={() => setKept((had) => ({ ...had, [name]: is[name] }))}
          aria-label={`Manter o meu: ${LABELS[name]}`}
        >
          Manter o meu
        </button>
      </div>
    );
  };
  const day = (name: "closes" | "due", note?: string) => (
    <DayField
      label={LABELS[name]}
      value={value[name]}
      onValue={type(name)}
      error={errorOf(name)}
      note={[note, Number(value[name]) > 28 && "Nos meses mais curtos, fica no último dia."].filter(Boolean).join(" ")}
    >
      {theirs(name)}
    </DayField>
  );
  // While it is being saved, what the live feed tells of is most likely that.
  const meanwhile = !busy && base && begun && base.revision !== begun.revision;
  return (
    <form ref={form} method="post" noValidate onSubmit={save}>
      {meanwhile && (
        <p class="meanwhile" role="alert">
          {base.changed_by ?? "Alguém"} mudou este cartão enquanto você editava. O que você escreveu continua aqui,
          e o resto é como está agora.
        </p>
      )}
      <div class="field">
        <Field
          label={LABELS.name}
          hint="Como vocês chamam o cartão na conversa."
          value={value.name}
          onValue={type("name")}
          input={input}
          maxLength={40}
          error={errorOf("name")}
          autocomplete="off"
        />
        {theirs("name")}
      </div>
      {day("closes", "O que for comprado nesse dia já vai para a fatura seguinte.")}
      {day("due")}
      {base && <p class="note">Se os dias mudarem, as faturas que já fecharam ficam como estão.</p>}
      {!base && list.loose > 0 && (
        <div class="scope">
          <label>
            <input type="checkbox" checked={take} onChange={(event) => setTake(event.currentTarget.checked)} />
            {list.loose === 1
              ? "A compra no crédito que está sem cartão é deste"
              : `As ${list.loose.toLocaleString("pt-BR")} compras no crédito que estão sem cartão são deste`}
          </label>
        </div>
      )}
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

interface DayFieldProps {
  label: string;
  value: string;
  onValue: (day: string) => void;
  error?: string;
  note: string;
  children: ComponentChildren;
}

function DayField({ label, value, onValue, error, note, children }: DayFieldProps) {
  const id = useId();
  return (
    <div class="field">
      <label for={id}>{label}</label>
      <select
        id={id}
        value={value}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || note ? `${id}-note` : undefined}
        onChange={(event) => onValue(event.currentTarget.value)}
      >
        {!value && <option value="">Escolha o dia</option>}
        {Array.from({ length: 31 }, (_, n) => (
          <option key={n} value={String(n + 1)}>
            {n + 1}
          </option>
        ))}
      </select>
      {error ? (
        <p id={`${id}-note`} class="error" role="alert">
          {error}
        </p>
      ) : (
        note && (
          <p id={`${id}-note`} class="note">
            {note}
          </p>
        )
      )}
      {children}
    </div>
  );
}

interface RemovingProps {
  one: CartaoShown;
  onDone: (now: Cartoes, said: string) => void;
  onBack: () => void;
}

function Removing({ one, onDone, onBack }: RemovingProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [seen] = useState(one.revision); // what the person is deciding on
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onDone(await removeCartao(one.id, { revision: seen }), `O cartão ${one.name} foi removido.`);
    } catch (problem) {
      setError(why(problem));
      setBusy(false);
    }
  }
  return (
    <div class="leave">
      <p>
        As faturas dele saem do Painel, e o nheww não avisa mais do vencimento. Os lançamentos continuam
        registrados, com o nome do cartão.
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
